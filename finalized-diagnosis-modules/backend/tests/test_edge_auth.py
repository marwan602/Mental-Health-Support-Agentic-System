"""Authentication, authorisation, input validation and injection edge cases."""
import pytest
from conftest import H, STRONG, clinician, new_patient
from fastapi.testclient import TestClient

from app import db
from app.main import app


def signup(c, **kw):
    body = {"name": "Edge User", "email": f"e{abs(hash(str(kw)))}@example.com", "password": STRONG, "age": 30, **kw}
    return c.post("/api/auth/signup", json=body, headers=H)


@pytest.fixture()
def c(client):
    return TestClient(client.app)


def test_duplicate_email_is_case_and_space_insensitive(c):
    assert signup(c, email="dup@example.com").status_code == 201
    other = TestClient(app)
    for variant in ("DUP@example.com", "  dup@example.com  ", "Dup@Example.COM"):
        r = signup(other, email=variant)
        assert r.status_code == 409 and r.json()["error"]["code"] == "EMAIL_TAKEN", variant


@pytest.mark.parametrize("email", ["", "plain", "a@b", "a b@c.com", "@x.com", "x@.com", "a@b@c.com", "x" * 250 + "@example.com"])
def test_invalid_emails_are_rejected(c, email):
    assert signup(c, email=email).status_code == 422


@pytest.mark.parametrize("age,code", [(17, "AGE_NOT_ELIGIBLE"), (0, "AGE_NOT_ELIGIBLE"), (-5, "INVALID_INPUT"), (131, "INVALID_INPUT")])
def test_age_boundaries_rejected(c, age, code):
    r = signup(c, age=age, email=f"age{age}@example.com")
    assert r.status_code == 422 and r.json()["error"]["code"] == code


@pytest.mark.parametrize("age", [18, 19, 65, 120])
def test_age_boundaries_accepted(c, age):
    assert signup(c, age=age, email=f"okage{age}@example.com").status_code == 201


@pytest.mark.parametrize("age", [30.5, "thirty", None, True])
def test_non_integer_ages_rejected(c, age):
    assert signup(c, age=age, email=f"bad{abs(hash(str(age)))}@example.com").status_code == 422


@pytest.mark.parametrize("name", ["", "   ", "x" * 101])
def test_bad_names_rejected(c, name):
    assert signup(c, name=name, email=f"n{abs(hash(name))}@example.com").status_code == 422


@pytest.mark.parametrize("name", ["محمد علي", "Zoë Müller-O'Brien", "李雷", "Barry 😀 Allen", "Robert'); DROP TABLE users;--", "<script>alert(1)</script>"])
def test_unicode_and_hostile_names_round_trip_unchanged(c, name):
    r = signup(c, name=name, email=f"u{abs(hash(name))}@example.com")
    assert r.status_code == 201 and r.json()["user"]["name"] == name
    assert c.get("/api/me").json()["user"]["name"] == name
    assert db.one("SELECT COUNT(*) AS n FROM users")["n"] >= 1                       # table still exists


@pytest.mark.parametrize("pw", ["short1", "nodigitsatall", "12345678", "        ", "a" * 201 + "1"])
def test_weak_or_oversized_passwords_rejected(c, pw):
    assert signup(c, password=pw, email=f"w{abs(hash(pw))}@example.com").status_code == 422


@pytest.mark.parametrize("pw", ["pass word 123", "كلمةالسر123", "Pa$$w0rd!!", "x1" * 50])
def test_unusual_but_valid_passwords_work(c, pw):
    em = f"pw{abs(hash(pw))}@example.com"
    assert signup(c, password=pw, email=em).status_code == 201
    c2 = TestClient(app)
    assert c2.post("/api/auth/login", json={"email": em, "password": pw}, headers=H).status_code == 200


@pytest.mark.smoke
def test_login_does_not_reveal_whether_the_email_exists(c):
    signup(c, email="exists@example.com")
    a = TestClient(app).post("/api/auth/login", json={"email": "exists@example.com", "password": "wrong-pass-1"}, headers=H)
    b = TestClient(app).post("/api/auth/login", json={"email": "nobody@example.com", "password": "wrong-pass-1"}, headers=H)
    assert (a.status_code, a.json()) == (b.status_code, b.json()) == (401, {"error": {"code": "BAD_CREDENTIALS", "message": "Email or password is not right."}})


@pytest.mark.smoke
def test_login_rate_limit_and_reset_on_success(c):
    signup(c, email="rate@example.com")
    for _ in range(8):
        assert TestClient(app).post("/api/auth/login", json={"email": "rate@example.com", "password": "nope-nope-1"}, headers=H).status_code == 401
    r = TestClient(app).post("/api/auth/login", json={"email": "rate@example.com", "password": STRONG}, headers=H)
    assert r.status_code == 429 and r.json()["error"]["code"] == "RATE_LIMITED"            # even the right password is refused during lock-out
    from app import main
    main._fails.clear()
    assert TestClient(app).post("/api/auth/login", json={"email": "rate@example.com", "password": STRONG}, headers=H).status_code == 200


@pytest.mark.smoke
def test_logout_invalidates_the_token_everywhere(c):
    signup(c, email="logout@example.com")
    token = c.cookies.get("hawen_session")
    assert c.post("/api/auth/logout", headers=H).status_code == 204
    stolen = TestClient(app, cookies={"hawen_session": token})
    assert stolen.get("/api/me").status_code == 401


def test_expired_and_tampered_cookies_are_refused(c):
    signup(c, email="expire@example.com")
    token = c.cookies.get("hawen_session")
    from app import security
    db.run("UPDATE auth_sessions SET expires_at='2000-01-01T00:00:00' WHERE token_hash=?", security.token_hash(token))
    assert TestClient(app, cookies={"hawen_session": token}).get("/api/me").status_code == 401
    for bad in (token[:-1] + ("A" if token[-1] != "A" else "B"), "", "x" * 500, "../../etc/passwd", "' OR 1=1 --"):
        assert TestClient(app, cookies={"hawen_session": bad}).get("/api/me").status_code == 401


def protected_routes():
    def _walk(routes):
        for r in routes:
            orig = getattr(r, "original_router", None)
            if orig is not None:
                yield from _walk(orig.routes)
            elif getattr(r, "routes", None):
                yield from _walk(r.routes)
            else:
                yield r

    out = []
    for r in _walk(app.routes):
        path = getattr(r, "path", "")
        if path.startswith("/api/") and not path.startswith(("/api/docs", "/api/openapi", "/api/internal/")):
            for m in getattr(r, "methods", set()) - {"HEAD", "OPTIONS"}:
                out.append((m, path))
    return sorted(out)


PUBLIC = {("POST", "/api/auth/signup"), ("POST", "/api/auth/login"), ("POST", "/api/auth/logout"), ("GET", "/api/crisis"), ("GET", "/api/health")}


def fill(path):
    return path.replace("{aid}", "x").replace("{sid}", "x").replace("{pid}", "x").replace("{key}", "mindfulness").replace("{eid}", "x") \
               .replace("{practice_id}", "x").replace("{activity_id}", "x").replace("{flag_id}", "x")


@pytest.mark.smoke
def test_every_protected_route_requires_login():
    anon = TestClient(app)
    routes = [(m, p) for m, p in protected_routes() if (m, p) not in PUBLIC]
    assert len(routes) > 40
    for m, p in routes:
        r = anon.request(m, fill(p), headers=H, json={} if m != "GET" else None)
        assert r.status_code == 401, (m, p, r.status_code)


def test_every_state_changing_route_requires_the_csrf_header(client):
    c = new_patient(app)
    routes = [(m, p) for m, p in protected_routes() if m in ("POST", "PUT", "PATCH", "DELETE")]
    for m, p in routes:
        r = c.request(m, fill(p), json={})                            # signed in, but no X-Requested-With
        assert r.status_code == 403 and r.json()["error"]["code"] == "CSRF", (m, p, r.status_code)


@pytest.mark.smoke
def test_roles_cannot_cross(client):
    pat, cl = new_patient(app), clinician(app)
    review = [(m, p) for m, p in protected_routes() if "/review/" in p or "/clinician/" in p]
    patient_only = [(m, p) for m, p in protected_routes() if "/review/" not in p and "/clinician/" not in p and (m, p) not in PUBLIC
                    and p not in ("/api/me", "/api/profile")]
    assert review and patient_only
    for m, p in review:
        assert pat.request(m, fill(p), headers=H, json={}).status_code == 403, ("patient reached", m, p)
    for m, p in patient_only:
        assert cl.request(m, fill(p), headers=H, json={}).status_code == 403, ("clinician reached", m, p)


@pytest.mark.parametrize("payload", ["'; DROP TABLE users; --", "\" OR \"1\"=\"1", "<img src=x onerror=alert(1)>", "${jndi:ldap://x}", "{{7*7}}", "\x00null\x00byte", "‮RTL", "a" * 3999])
def test_hostile_strings_in_chat_are_stored_verbatim_and_harmless(client, payload):
    from conftest import settle_assessment
    c = new_patient(app)
    v = c.post("/api/assessments", headers=H).json()
    r = c.post(f"/api/assessments/{v['assessment_id']}/replies", json={"question_id": v["question"]["question_id"], "text": payload}, headers=H)
    assert r.status_code in (202, 422)
    if r.status_code == 202:
        settle_assessment(c, v["assessment_id"])
        texts = [m["text"] for m in c.get(f"/api/assessments/{v['assessment_id']}").json()["messages"]]
        assert payload.strip() in texts
    assert db.one("SELECT COUNT(*) AS n FROM users")["n"] > 0


def test_oversized_and_malformed_bodies(client):
    c = new_patient(app)
    v = c.post("/api/assessments", headers=H).json()
    aid, q = v["assessment_id"], v["question"]["question_id"]
    assert c.post(f"/api/assessments/{aid}/replies", json={"question_id": q, "text": "x" * 4001}, headers=H).status_code == 422
    assert c.post(f"/api/assessments/{aid}/replies", json={"question_id": q, "text": ""}, headers=H).status_code == 422
    assert c.post(f"/api/assessments/{aid}/replies", json={"question_id": q, "text": "   \n\t "}, headers=H).status_code == 422
    assert c.post(f"/api/assessments/{aid}/replies", json={"question_id": q}, headers=H).status_code == 422
    assert c.post(f"/api/assessments/{aid}/replies", json={"question_id": q, "text": ["a"]}, headers=H).status_code == 422
    assert c.post(f"/api/assessments/{aid}/replies", content=b"not json", headers={**H, "Content-Type": "application/json"}).status_code == 422
    assert c.post(f"/api/assessments/{aid}/replies", json={"question_id": "q" * 65, "text": "hi"}, headers=H).status_code == 422
    assert c.get(f"/api/assessments/{aid}").json()["accepted_replies"] == 0                   # nothing was accepted


@pytest.mark.smoke
def test_patients_cannot_read_or_write_each_others_data(client):
    from conftest import complete_assessment, ready_plan, run_session
    a, b = new_patient(app, "Alice"), new_patient(app, "Bob")
    aid = complete_assessment(a)
    ready_plan(a)
    sid = run_session(a)["session_id"]
    pid = a.get("/api/home").json()["practices"][0]["id"]
    eid = a.post("/api/journal", json={"title": "mine", "body": "private"}, headers=H).json()["id"]
    for method, path, body in [("GET", f"/api/assessments/{aid}", None), ("POST", f"/api/assessments/{aid}/end", {}),
                               ("POST", f"/api/assessments/{aid}/replies", {"question_id": "q", "text": "hi"}),
                               ("GET", f"/api/therapy/sessions/{sid}", None), ("POST", f"/api/therapy/sessions/{sid}/end", {}),
                               ("POST", f"/api/therapy/sessions/{sid}/replies", {"text": "hi", "turn_id": "t"}),
                               ("POST", f"/api/therapy/sessions/{sid}/feedback", {"rating": 5}),
                               ("POST", f"/api/practices/{pid}/toggle", {}), ("DELETE", f"/api/journal/{eid}", None)]:
        r = b.request(method, path, headers=H, json=body)
        assert r.status_code == 404, (method, path, r.status_code, r.text)
    assert b.get("/api/home").json()["practices"] == [] and b.get("/api/journal").json()["entries"] == []
    assert b.get("/api/plan").json()["status"] == "none" and a.get("/api/plan").json()["status"] != "none"


def test_clinician_cannot_see_patients_assigned_to_another_clinician(client):
    from conftest import complete_assessment
    from app import security
    p = new_patient(app, "Assigned Elsewhere")
    aid = complete_assessment(p)
    other = db.new_id()
    db.run("INSERT INTO users(id, name, email, password_hash, role, age, created_at) VALUES(?,?,?,?,?,?,?)",
           other, "Dr Other", "other.clinician@hawen.demo", security.hash_password("Clinician-demo-2"), "clinician", None, db.now())
    db.run("UPDATE assignments SET clinician_id=? WHERE patient_id=?", other, p.user["id"])
    cl = clinician(app)
    pid = p.user["id"]
    for path in (f"/api/review/patients/{pid}", f"/api/review/assessments/{aid}", f"/api/review/patients/{pid}/plan", f"/api/review/patients/{pid}/progress"):
        assert cl.get(path).status_code == 404, path
    assert all(i["patient_id"] != pid for i in cl.get("/api/review/queue").json()["items"])
    assert cl.post(f"/api/review/assessments/{aid}/outcome", json={"outcome": "agree"}, headers=H).status_code == 404
    assert cl.post(f"/api/review/patients/{pid}/plan/decision", json={"decision": "approve", "rationale": "x"}, headers=H).status_code == 404


def test_parallel_signups_do_not_lock_the_database(client):
    from concurrent.futures import ThreadPoolExecutor

    def go(i):
        return TestClient(app).post("/api/auth/signup", json={"name": f"Par {i}", "email": f"par{i}@example.com", "password": STRONG, "age": 30}, headers=H).status_code
    with ThreadPoolExecutor(max_workers=12) as ex:
        codes = list(ex.map(go, range(24)))
    assert codes.count(201) == 24, codes


def test_same_email_race_creates_exactly_one_account(client):
    from concurrent.futures import ThreadPoolExecutor

    def go(_):
        return TestClient(app).post("/api/auth/signup", json={"name": "Race", "email": "race@example.com", "password": STRONG, "age": 30}, headers=H).status_code
    with ThreadPoolExecutor(max_workers=8) as ex:
        codes = list(ex.map(go, range(8)))
    assert codes.count(201) == 1 and set(codes) <= {201, 409}, codes
    assert db.one("SELECT COUNT(*) AS n FROM users WHERE email='race@example.com'")["n"] == 1
