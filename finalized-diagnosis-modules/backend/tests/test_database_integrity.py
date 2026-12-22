"""The database stays meaningful: after real journeys through the API, every row points at the right parent, nothing sensitive is stored in the clear,
data survives an app restart, and deleting an account removes everything. Uses the same checks as tests/inspect_db.py --check."""
import sqlite3
import sys
import uuid
from pathlib import Path

import pytest
from conftest import H, STRONG, clinician, complete_assessment, new_patient, wait_for
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent))
import inspect_db  # noqa: E402

from app import config  # noqa: E402


def conn():
    return inspect_db.connect(str(config.DB_PATH))


def journey(app):
    """Sign up, finish the assessment, wait for the plan, run one therapy session; returns (client, ids)."""
    c = new_patient(app, name="Database Check")
    complete_assessment(c)
    plan = wait_for(lambda: c.get("/api/plan").json(), lambda p: p["status"] in ("ready", "failed"))
    assert plan["status"] == "ready"
    sid = c.post("/api/therapy/sessions", headers=H).json()["session_id"]
    t = wait_for(lambda: c.get(f"/api/therapy/sessions/{sid}").json(), lambda s: s["state"] != "preparing")
    for i in range(8):
        if t["state"] == "complete":
            break
        c.post(f"/api/therapy/sessions/{sid}/replies", json={"text": f"message {i}", "turn_id": str(uuid.uuid4())}, headers=H)
        t = wait_for(lambda: c.get(f"/api/therapy/sessions/{sid}").json(), lambda s: s["state"] in ("awaiting_reply", "complete"))
    assert t["state"] == "complete"
    c.post("/api/checkins", json={"answers": [1, 1, 1, 1, 1, 0, 1, 1, 1, 1]}, headers=H)
    c.post("/api/journal", json={"title": "A day", "body": "Notes to myself", "tag": "mood"}, headers=H)
    return c, sid


@pytest.fixture(scope="module")
def done(client):
    return journey(client.app)


@pytest.mark.smoke
def test_a_full_journey_leaves_a_consistent_database(done):
    problems = inspect_db.check(conn())
    assert problems == [], problems


def test_rows_for_each_module_are_linked_to_the_same_patient(done):
    c, sid = done
    uid = c.user["id"]
    with conn() as k:
        a = k.execute("SELECT * FROM assessments WHERE patient_id=?", (uid,)).fetchone()
        p = k.execute("SELECT * FROM plans WHERE patient_id=?", (uid,)).fetchone()
        s = k.execute("SELECT * FROM therapy_sessions WHERE id=?", (sid,)).fetchone()
        assert a["state"] == "complete" and a["handoff_json"]                         # module 1 output exists
        assert p["assessment_id"] == a["id"] and p["status"] == "ready"               # module 2 was built from module 1
        assert s["plan_id"] == p["id"] and s["patient_id"] == uid and s["state"] == "complete"   # module 3 was built from module 2
        assert k.execute("SELECT count(*) FROM assessment_messages WHERE assessment_id=?", (a["id"],)).fetchone()[0] >= a["accepted_replies"]
        assert k.execute("SELECT count(*) FROM therapy_messages WHERE session_id=?", (sid,)).fetchone()[0] >= 2
        assert k.execute("SELECT count(*) FROM assignments WHERE patient_id=?", (uid,)).fetchone()[0] == 1   # a clinician sees this patient
        assert k.execute("SELECT count(*) FROM practices WHERE patient_id=?", (uid,)).fetchone()[0] >= 1      # homework came out of the session
        assert k.execute("SELECT count(*) FROM checkins WHERE patient_id=?", (uid,)).fetchone()[0] == 1
        assert k.execute("SELECT count(*) FROM journal_entries WHERE patient_id=?", (uid,)).fetchone()[0] == 1
        assert k.execute("SELECT count(*) FROM audit WHERE actor_id=?", (uid,)).fetchone()[0] >= 1             # actions are written to the audit log


@pytest.mark.smoke
def test_passwords_and_login_tokens_are_never_stored_in_the_clear(done):
    c, _ = done
    with conn() as k:
        user = k.execute("SELECT password_hash FROM users WHERE id=?", (c.user["id"],)).fetchone()
        assert STRONG not in user["password_hash"] and user["password_hash"].startswith("scrypt")
        token = c.cookies.get(config.COOKIE_NAME)
        assert token and k.execute("SELECT count(*) FROM auth_sessions WHERE token_hash=?", (token,)).fetchone()[0] == 0   # only a hash is stored
        assert k.execute("SELECT count(*) FROM auth_sessions WHERE user_id=?", (c.user["id"],)).fetchone()[0] == 1
    export = str(c.post("/api/me/export", headers=H).json())
    assert "password" not in export.lower() and "scrypt" not in export


def test_login_sessions_last_two_weeks_and_are_kept_in_the_database(done):
    c, _ = done
    with conn() as k:
        row = k.execute("SELECT expires_at FROM auth_sessions WHERE user_id=?", (c.user["id"],)).fetchone()
    from datetime import datetime, timezone
    left = (datetime.fromisoformat(row["expires_at"]) - datetime.now(timezone.utc)).days
    assert config.SESSION_DAYS - 1 <= left <= config.SESSION_DAYS


def test_data_and_login_survive_closing_and_reopening_the_app(done):
    """Simulates 'close the app, open it tomorrow': a brand-new app start reads the same file, the saved cookie still works,
    and signing in again with email and password reaches the same account."""
    from app.main import app
    c, sid = done
    before = c.get("/api/home").json()
    cookie = c.cookies.get(config.COOKIE_NAME)
    with TestClient(app) as restarted:                        # entering the context runs the app's start-up again
        restarted.cookies.set(config.COOKIE_NAME, cookie)
        assert restarted.get("/api/me").json()["user"]["email"] == c.email          # still signed in
        assert restarted.get("/api/home").json()["stage"] == before["stage"]
        assert restarted.get(f"/api/therapy/sessions/{sid}").json()["state"] == "complete"
        fresh = TestClient(app)                               # a different browser: sign in with email and password
        r = fresh.post("/api/auth/login", json={"email": c.email, "password": STRONG}, headers=H)
        assert r.status_code == 200 and r.json()["user"]["id"] == c.user["id"]
        assert fresh.get("/api/home").json()["stage"] == before["stage"]


def test_wrong_password_and_logout_do_not_expose_or_delete_data(done):
    c, _ = done
    other = TestClient(c.app)
    assert other.post("/api/auth/login", json={"email": c.email, "password": "Wrong-pass-9"}, headers=H).status_code == 401
    other.post("/api/auth/login", json={"email": c.email, "password": STRONG}, headers=H)
    other.post("/api/auth/logout", headers=H)
    assert other.get("/api/home").status_code == 401                      # logged out
    with conn() as k:
        assert k.execute("SELECT count(*) FROM assessments WHERE patient_id=?", (c.user["id"],)).fetchone()[0] == 1   # data untouched


def test_patients_cannot_see_each_others_rows(client):
    a, b = new_patient(client.app, "Alpha"), new_patient(client.app, "Beta")
    aid = a.post("/api/assessments", headers=H).json()["assessment_id"]
    assert b.get(f"/api/assessments/{aid}").status_code in (403, 404)


def test_the_clinician_sees_the_patient_through_the_assignment_row(done):
    c, _ = done
    listing = clinician(c.app).get("/api/review/patients").json()
    ids = {p.get("patient_id") or p.get("id") for p in (listing if isinstance(listing, list) else listing.get("patients", []))}
    assert c.user["id"] in ids, listing


def test_deleting_an_account_removes_every_row_of_that_person(client):
    c, sid = journey(client.app)
    uid = c.user["id"]
    assert c.post("/api/me/delete", json={"password": "Wrong-pass-9"}, headers=H).status_code == 401      # the password is required
    with conn() as k:
        assert k.execute("SELECT count(*) FROM users WHERE id=?", (uid,)).fetchone()[0] == 1
    assert c.post("/api/me/delete", json={"password": STRONG}, headers=H).json() == {"deleted": True}
    with conn() as k:
        assert k.execute("SELECT count(*) FROM users WHERE id=?", (uid,)).fetchone()[0] == 0
        for t in ("assessments", "plans", "therapy_sessions", "practices", "checkins", "journal_entries", "assignments", "auth_sessions", "therapy_state",
                  "session_feedback", "safety_flags", "talk_messages"):
            col = "user_id" if t == "auth_sessions" else "patient_id"
            assert k.execute(f"SELECT count(*) FROM {t} WHERE {col}=?", (uid,)).fetchone()[0] == 0, t
        assert k.execute("SELECT count(*) FROM therapy_messages WHERE session_id=?", (sid,)).fetchone()[0] == 0
    assert inspect_db.check(conn()) == []                       # deleting one person leaves no orphans behind


def test_the_checker_really_detects_damage(tmp_path):
    """A health check that never fails is worthless: build a broken copy and confirm each kind of damage is reported."""
    bad = tmp_path / "bad.sqlite3"
    src = sqlite3.connect(str(config.DB_PATH))
    dst = sqlite3.connect(str(bad))
    src.backup(dst)
    dst.execute("PRAGMA foreign_keys=OFF")
    dst.execute("INSERT INTO plans(id,patient_id,assessment_id,status,mode,decision,created_at) VALUES('x','nobody','nothing','ready','fixture','pending','now')")
    dst.execute("UPDATE users SET password_hash='plain-text-password' WHERE role='clinician'")
    dst.commit()
    found = {name for name, _ in inspect_db.check(inspect_db.connect(str(bad)))}
    assert "every patient-owned row points at an existing user" in found
    assert "every plan comes from an existing assessment" in found
    assert "passwords are stored hashed, never as plain text" in found
    dst.close()


def test_postgres_sql_translation_and_health_backend(client):
    from app import db as app_db

    # Question marks outside quotes become %s; inside quotes stay literal; % is doubled for psycopg2.
    sql = "SELECT * FROM users WHERE email=? AND bio LIKE ? AND note='what? 100% ok' AND label='it''s ?%'"
    translated = app_db._translate_sql(sql)
    assert translated == "SELECT * FROM users WHERE email=%s AND bio LIKE %s AND note='what? 100%% ok' AND label='it''s ?%%'"

    # URL normalization upgrades postgres:// and adds sslmode=require for remote hosts.
    assert app_db._normalize_database_url("postgres://u:p@db.example.supabase.co:5432/postgres") == (
        "postgresql://u:p@db.example.supabase.co:5432/postgres?sslmode=require"
    )
    assert app_db._normalize_database_url("postgresql://u:p@localhost:5432/haven") == (
        "postgresql://u:p@localhost:5432/haven"
    )

    health = client.get("/api/health").json()
    assert health["ok"] is True
    assert health["database"] in ("sqlite", "postgres")
