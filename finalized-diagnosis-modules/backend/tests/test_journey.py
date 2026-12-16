"""End-to-end journey through the real API with the module stand-ins (HAWEN_MODE=fixture)."""
import uuid

import pytest
from conftest import H, wait_for
from fastapi.testclient import TestClient

REPLIES = ["I've felt low for about three weeks. Mornings are the worst.",
           "I've been putting things off. Even making breakfast feels like a lot some days.",
           "I wake up early and feel tired most of the day.",
           "I stopped going to football on Sundays.",
           "It started around when work got busier."]


def signup(client, email, age=30):
    r = client.post("/api/auth/signup", json={"name": "Barry Allen", "email": email, "password": "Strong-pass-1", "age": age}, headers=H)
    return r


def reply(client, aid, view, text):
    return client.post(f"/api/assessments/{aid}/replies", json={"question_id": view["question"]["question_id"], "text": text,
                                                                  "idempotency_key": uuid.uuid4().hex}, headers=H)


def settle(client, aid):
    return wait_for(lambda: client.get(f"/api/assessments/{aid}").json(), lambda v: v["state"] != "processing")


@pytest.fixture(scope="module")
def patient(client):
    r = signup(client, "barry@example.com")
    assert r.status_code == 201, r.text
    return r.json()["user"]


def test_auth_guards_and_csrf(client):
    anon = TestClient(client.app)
    assert anon.get("/api/home").status_code == 401
    assert anon.post("/api/auth/login", json={"email": "x@y.z", "password": "bad"}).status_code == 403     # no CSRF header
    assert anon.post("/api/auth/login", json={"email": "x@y.z", "password": "bad"}, headers=H).status_code == 401
    assert signup(anon, "young@example.com", age=17).json()["error"]["code"] == "AGE_NOT_ELIGIBLE"
    assert anon.post("/api/auth/signup", json={"name": "A B", "email": "weak@example.com", "password": "short", "age": 30}, headers=H).json()["error"]["code"] == "WEAK_PASSWORD"


@pytest.mark.smoke
def test_full_patient_journey(client, patient):
    home = client.get("/api/home").json()
    assert home["stage"] == "assessment_not_started"

    # ---- module 1: assessment
    v = client.post("/api/assessments", headers=H).json()
    aid = v["assessment_id"]
    assert v["state"] == "awaiting_reply" and "AI assessment assistant" in v["messages"][0]["text"]
    assert client.post("/api/assessments", headers=H).json()["assessment_id"] == aid          # resumes, does not duplicate

    # crisis wording is stopped before it reaches the engine and is not stored
    bad = reply(client, aid, v, "I keep thinking about suicide")
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "OUT_OF_SCOPE_CONTENT"
    assert all("suicide" not in m["text"] for m in client.get(f"/api/assessments/{aid}").json()["messages"])

    first = reply(client, aid, v, REPLIES[0])
    assert first.status_code == 202
    v = settle(client, aid)
    assert v["state"] == "awaiting_reply" and v["accepted_replies"] == 1

    # duplicate and conflicting replies to an already-answered question
    qid_old = v["messages"][0]["question_id"]
    same = client.post(f"/api/assessments/{aid}/replies", json={"question_id": qid_old, "text": REPLIES[0]}, headers=H)
    assert same.status_code == 200 or same.status_code == 202
    conflict = client.post(f"/api/assessments/{aid}/replies", json={"question_id": qid_old, "text": "something else"}, headers=H)
    assert conflict.status_code == 409 and conflict.json()["error"]["code"] == "REPLY_CONFLICT"
    stale = client.post(f"/api/assessments/{aid}/replies", json={"question_id": "q_nope", "text": "hi"}, headers=H)
    assert stale.json()["error"]["code"] in ("QUESTION_MISMATCH", "REPLY_CONFLICT")

    for text in REPLIES[1:]:
        reply(client, aid, v, text)
        v = settle(client, aid)
    reply(client, aid, v, "Nothing else comes to mind.")
    v = settle(client, aid)
    assert v["state"] == "complete" and v["end_reason"] == "completed"
    assert v["result"]["title"] == "Depression-related symptoms" and v["result"]["plan_available"] is True
    assert "not a confirmed clinical diagnosis" in v["result"]["not_diagnosis_notice"]

    # ---- hand-off to module 2: plan is created automatically
    plan = wait_for(lambda: client.get("/api/plan").json(), lambda p: p["status"] in ("ready", "failed"))
    assert plan["status"] == "ready", plan
    body = plan["plan"]
    assert len(body["weeks"]) == 12 and body["weeks"][0]["focus"] == "Assessment & Psychoeducation"
    text = str(body)
    assert "F32" not in text and "PHQ" not in text and "CORE-10" not in text and "[G" not in text    # patient view is sanitised

    # ---- module 3: therapy session
    info = client.get("/api/home").json()
    assert info["stage"] == "plan_ready" and info["next_session"]["can_start"] is True
    t = client.post("/api/therapy/sessions", headers=H)
    assert t.status_code == 201
    sid = t.json()["session_id"]
    assert client.post("/api/therapy/sessions", headers=H).json()["error"]["code"] == "SESSION_ACTIVE"
    t = wait_for(lambda: client.get(f"/api/therapy/sessions/{sid}").json(), lambda s: s["state"] != "preparing")
    assert t["state"] == "awaiting_reply" and t["agenda"]["objectives"][0]["phase"] == "CHECK_IN"
    phases = []
    for i in range(6):
        if t["state"] == "complete":
            break
        turn = str(uuid.uuid4())
        r = client.post(f"/api/therapy/sessions/{sid}/replies", json={"text": f"patient message {i}", "turn_id": turn}, headers=H)
        assert r.status_code == 202
        dup = client.post(f"/api/therapy/sessions/{sid}/replies", json={"text": f"patient message {i}", "turn_id": turn}, headers=H)
        assert dup.status_code == 202                                                          # same turn_id is idempotent
        t = wait_for(lambda: client.get(f"/api/therapy/sessions/{sid}").json(), lambda s: s["state"] in ("awaiting_reply", "complete"))
        phases.append(t["phase"])
    assert t["state"] == "complete", phases
    assert "practice" in phases and "wrap_up" in phases
    assert sum(1 for m in t["messages"] if m["speaker"] == "patient") == 6                      # no double-counted turns
    assert t["summary"]["homework"], t["summary"]

    home = client.get("/api/home").json()
    assert home["practices"] and home["practices"][0]["done"] is False and home["next_session"]["number"] == 2
    pid = home["practices"][0]["id"]
    assert client.post(f"/api/practices/{pid}/toggle", headers=H).json()["done"] is True


@pytest.mark.smoke
def test_clinician_review(client, patient):
    c = TestClient(client.app)
    r = c.post("/api/auth/login", json={"email": "clinician@hawen.demo", "password": "Clinician-demo-1"}, headers=H)
    assert r.status_code == 200 and r.json()["user"]["role"] == "clinician"
    assert c.get("/api/home").status_code == 403                       # role guard
    q = c.get("/api/review/queue").json()
    kinds = {i["kind"] for i in q["items"]}
    assert q["due"] >= 2 and kinds == {"assessment", "plan"}
    pid = q["items"][0]["patient_id"]
    case = c.get(f"/api/review/patients/{pid}").json()
    aid = next(s["id"] for s in case["sections"] if s["key"] == "assessment")
    a = c.get(f"/api/review/assessments/{aid}").json()
    assert a["provisional"] is True and a["evidence"] and a["transcript"][0]["message_id"] == "m0001"
    quote = a["evidence"][0]
    assert quote["quote"] in next(m["text"] for m in a["transcript"] if m["message_id"] == quote["message_id"])   # quote grounded in its cited message
    assert c.post(f"/api/review/assessments/{aid}/outcome", json={"outcome": "agree", "interpretation": "Consistent."}, headers=H).status_code == 200

    plan = c.get(f"/api/review/patients/{pid}/plan").json()
    assert plan["raw_text"] and "F32" in plan["raw_text"] and plan["plan"]["weeks"]
    assert c.post(f"/api/review/patients/{pid}/plan/decision", json={"decision": "approve", "rationale": ""}, headers=H).status_code == 422
    assert c.post(f"/api/review/patients/{pid}/plan/decision", json={"decision": "approve", "rationale": "Fits the assessment."}, headers=H).status_code == 200
    sid = next(s["sessions"][0]["session_id"] for s in case["sections"] if s["key"] == "sessions")
    sd = c.get(f"/api/review/sessions/{sid}").json()
    assert sd["turns"] == 6 and sd["updates"]["homework"]

    # another patient is invisible to this patient, and an unassigned id is a 404
    other = TestClient(client.app)
    signup(other, "someone@example.com")
    assert other.get(f"/api/assessments/{aid}").status_code == 404
    assert other.get(f"/api/review/assessments/{aid}").status_code == 403


@pytest.mark.smoke
def test_end_early_gives_no_plan(client):
    c = TestClient(client.app)
    signup(c, "early@example.com")
    v = c.post("/api/assessments", headers=H).json()
    aid = v["assessment_id"]
    reply(c, aid, v, "I feel low.")
    v = settle(c, aid)
    assert c.post(f"/api/assessments/{aid}/end", headers=H).status_code == 202
    v = settle(c, aid)
    assert v["state"] == "complete" and v["end_reason"] == "participant_stop" and v["result"]["stopped_early"] is True
    assert v["result"]["title"] == "Not enough to go on yet" and v["result"]["plan_available"] is False
    assert c.get("/api/plan").json()["status"] == "none" and c.get("/api/plan").json()["gate"]["allowed"] is False
    assert c.post("/api/plan/generate", headers=H).json()["error"]["code"] == "GATE_BLOCKED"
    assert c.post("/api/therapy/sessions", headers=H).json()["error"]["code"] == "PLAN_NOT_READY"
