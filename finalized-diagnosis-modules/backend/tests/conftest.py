import os
import sys
import tempfile
from pathlib import Path

_tmp = tempfile.mkdtemp(prefix="hawen-test-")
os.environ["HAWEN_DATA"] = _tmp
os.environ["DATABASE_URL"] = os.environ.get("HAWEN_TEST_DATABASE_URL", "")
os.environ.setdefault("HAWEN_MODE", "fixture")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

H = {"X-Requested-With": "hawen"}


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


def wait_for(fn, ok, timeout=20.0, step=0.1):
    import time
    end = time.time() + timeout
    last = None
    while time.time() < end:
        last = fn()
        if ok(last):
            return last
        time.sleep(step)
    raise AssertionError(f"timed out; last value: {last}")


# ---------------------------------------------------------------- shared helpers for the edge-case suites ---
import itertools  # noqa: E402
import uuid  # noqa: E402

_n = itertools.count(1)
STRONG = "Strong-pass-1"


def new_patient(app, name="Test Patient", age=30, email=None):
    """A signed-in TestClient for a fresh patient."""
    c = TestClient(app)
    email = email or f"p{next(_n)}-{uuid.uuid4().hex[:6]}@example.com"
    r = c.post("/api/auth/signup", json={"name": name, "email": email, "password": STRONG, "age": age}, headers=H)
    assert r.status_code == 201, r.text
    c.email = email
    c.user = r.json()["user"]
    return c


def clinician(app):
    c = TestClient(app)
    r = c.post("/api/auth/login", json={"email": "clinician@hawen.demo", "password": "Clinician-demo-1"}, headers=H)
    assert r.status_code == 200, r.text
    return c


def settle_assessment(c, aid, timeout=20):
    return wait_for(lambda: c.get(f"/api/assessments/{aid}").json(), lambda v: v["state"] != "processing", timeout)


TEXTS = ["I've felt low for about three weeks.", "I've been putting things off.", "I wake up early and feel tired.",
         "I stopped going to football.", "It started when work got busier.", "Nothing else comes to mind."]


def complete_assessment(c):
    v = c.post("/api/assessments", headers=H).json()
    aid = v["assessment_id"]
    for t in TEXTS * 2:
        if v["state"] == "complete":
            break
        r = c.post(f"/api/assessments/{aid}/replies", json={"question_id": v["question"]["question_id"], "text": t, "idempotency_key": uuid.uuid4().hex}, headers=H)
        assert r.status_code == 202, r.text
        v = settle_assessment(c, aid)
    assert v["state"] == "complete", v
    return aid


def ready_plan(c, timeout=20):
    return wait_for(lambda: c.get("/api/plan").json(), lambda p: p["status"] in ("ready", "failed", "approved", "returned"), timeout)


def settle_session(c, sid, states=("awaiting_reply", "complete", "failed"), timeout=20):
    return wait_for(lambda: c.get(f"/api/therapy/sessions/{sid}").json(), lambda s: s["state"] in states, timeout)


def run_session(c, turns=8):
    """Start a session and talk until it completes. Returns the final view."""
    r = c.post("/api/therapy/sessions", headers=H)
    assert r.status_code == 201, r.text
    sid = r.json()["session_id"]
    t = settle_session(c, sid)
    for i in range(turns):
        if t["state"] == "complete":
            break
        assert c.post(f"/api/therapy/sessions/{sid}/replies", json={"text": f"message {i}", "turn_id": uuid.uuid4().hex}, headers=H).status_code == 202
        t = settle_session(c, sid)
    assert t["state"] == "complete", t
    return t


def journey_patient(app, name="Journey Patient"):
    """A patient who finished the assessment and has a ready plan."""
    c = new_patient(app, name)
    complete_assessment(c)
    assert ready_plan(c)["status"] == "ready"
    return c


@pytest.fixture(autouse=True, scope="session")
def _app_started(client):
    """Every test runs against a started app (database created, clinician seeded, jobs recovered)."""
    return client
