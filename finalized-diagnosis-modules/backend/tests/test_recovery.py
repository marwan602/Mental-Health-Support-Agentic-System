"""A reply that was accepted (saved) but never processed, because the app stopped, is finished after restart without retyping."""
import pytest
import uuid

from conftest import H, wait_for  # noqa: F401

from app import assessment_service, core, db, security, therapy_service


def make_patient(email):
    uid = db.new_id()
    db.run("INSERT INTO users(id, name, email, password_hash, role, age, created_at) VALUES(?,?,?,?,?,?,?)",
           uid, "Rae Stone", email, security.hash_password("Recover-pass-1"), "patient", 28, db.now())
    return dict(db.one("SELECT * FROM users WHERE id=?", uid))


def test_unprocessed_assessment_reply_is_recovered(client, monkeypatch):
    p = make_patient("recover1@example.com")
    v = assessment_service.start(p)
    aid = v["assessment_id"]
    queued = []

    def fake_enqueue(kind, ref):        # the process "dies" right after the reply is saved
        db.run("INSERT INTO jobs(id, kind, ref, status, created_at, updated_at) VALUES(?,?,?,?,?,?)", db.new_id(), kind, ref, "queued", db.now(), db.now())
        queued.append(ref)
        return ""
    monkeypatch.setattr(core, "enqueue", fake_enqueue)
    out = assessment_service.submit(p, aid, v["question"]["question_id"], "I have felt low for weeks.", uuid.uuid4().hex)
    assert out["state"] == "processing" and queued
    monkeypatch.undo()

    core.reset_adapters()                                   # fresh adapters, like a new process
    assert core.recover_jobs() >= 1
    after = wait_for(lambda: assessment_service.view(aid), lambda x: x["state"] != "processing")
    assert after["state"] == "awaiting_reply" and after["accepted_replies"] == 1
    assert [m["speaker"] for m in after["messages"]] == ["interviewer", "patient", "interviewer"]      # no lost or doubled message


def test_job_rerun_is_idempotent(client):
    p = make_patient("recover2@example.com")
    v = assessment_service.start(p)
    aid = v["assessment_id"]
    assessment_service.submit(p, aid, v["question"]["question_id"], "Low mood.", None)
    wait_for(lambda: assessment_service.view(aid), lambda x: x["state"] != "processing")
    rid = db.one("SELECT id FROM assessment_replies WHERE assessment_id=?", aid)["id"]
    assessment_service.run_turn(rid)                        # run the finished job again
    again = assessment_service.view(aid)
    assert again["accepted_replies"] == 1 and sum(1 for m in again["messages"] if m["speaker"] == "interviewer") == 2


@pytest.mark.smoke
def test_unexpected_crash_in_a_job_marks_the_item_failed_not_stuck(client, monkeypatch):
    p = make_patient("crash1@example.com")
    v = assessment_service.start(p)
    aid = v["assessment_id"]
    ad = core.adapter_for_assessment("fixture")
    monkeypatch.setattr(ad, "reply", lambda *a, **k: (_ for _ in ()).throw(ZeroDivisionError("boom")))
    assessment_service.submit(p, aid, v["question"]["question_id"], "I feel low.", None)
    after = wait_for(lambda: assessment_service.view(aid), lambda x: x["state"] != "processing")
    assert after["state"] == "failed" and "UNEXPECTED" in (after["error"] or "")
    assert after["can_retry"] is True


def test_failed_assessment_turn_can_be_retried_and_continues(client, monkeypatch):
    from conftest import new_patient, settle_assessment
    from app.main import app
    from app.ports import EngineError

    c = new_patient(app, email="retry-assess@example.com")
    v = c.post("/api/assessments", headers=H).json()
    aid = v["assessment_id"]
    ad = core.adapter_for_assessment("fixture")
    orig_reply = ad.reply
    calls = {"n": 0}

    def flaky_reply(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise EngineError("ENGINE_FAILED", "Transient upstream error", retryable=False)
        return orig_reply(*a, **k)

    monkeypatch.setattr(ad, "reply", flaky_reply)
    r = c.post(f"/api/assessments/{aid}/replies", json={"question_id": v["question"]["question_id"], "text": "Sleep has been rough."}, headers=H)
    assert r.status_code == 202
    failed = settle_assessment(c, aid)
    assert failed["state"] == "failed" and failed["can_retry"] is True

    # Retry the exact saved turn via HTTP without retyping
    r2 = c.post(f"/api/assessments/{aid}/retry", headers=H)
    assert r2.status_code == 202
    recovered = settle_assessment(c, aid)
    assert recovered["state"] == "awaiting_reply"
    assert recovered["accepted_replies"] == 1
    assert [m["speaker"] for m in recovered["messages"]] == ["interviewer", "patient", "interviewer"]


def test_failed_therapy_turn_can_be_retried_and_continues(client, monkeypatch):
    from conftest import journey_patient, settle_session
    from app.main import app
    from app.ports import EngineError

    c = journey_patient(app)
    sid = c.post("/api/therapy/sessions", headers=H).json()["session_id"]
    s = settle_session(c, sid)
    assert s["state"] == "awaiting_reply"

    ad = core.adapter("therapy")
    orig_reply = ad.reply
    calls = {"n": 0}

    def flaky_therapy(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise EngineError("ENGINE_FAILED", "Upstream model error", retryable=False)
        return orig_reply(*a, **k)

    monkeypatch.setattr(ad, "reply", flaky_therapy)
    r = c.post(f"/api/therapy/sessions/{sid}/replies", json={"text": "I felt drained all week.", "turn_id": uuid.uuid4().hex}, headers=H)
    assert r.status_code == 202
    failed = settle_session(c, sid)
    assert failed["state"] == "failed" and failed["can_retry"] is True

    r2 = c.post(f"/api/therapy/sessions/{sid}/retry", headers=H)
    assert r2.status_code == 202
    recovered = settle_session(c, sid)
    assert recovered["state"] == "awaiting_reply"
    assert [m["speaker"] for m in recovered["messages"]] == ["therapist", "patient", "therapist"]


@pytest.mark.smoke
def test_live_therapy_rehydrates_after_restart(client, monkeypatch):
    from conftest import journey_patient, settle_session
    from app.main import app

    c = journey_patient(app)
    sid = c.post("/api/therapy/sessions", headers=H).json()["session_id"]
    s = settle_session(c, sid)
    assert s["state"] == "awaiting_reply"

    ad = core.adapter("therapy")
    rehydrated = {"called": False, "history_len": 0}
    alive_state = {"ok": False}

    monkeypatch.setattr(ad, "alive", lambda ref: alive_state["ok"])

    def fake_restore(ref, record, previous, agenda, history):
        rehydrated["called"] = True
        rehydrated["history_len"] = len(history)
        alive_state["ok"] = True
        return True

    monkeypatch.setattr(ad, "restore", fake_restore)
    r = c.post(f"/api/therapy/sessions/{sid}/replies", json={"text": "Picking up after a restart.", "turn_id": uuid.uuid4().hex}, headers=H)
    assert r.status_code == 202
    after = settle_session(c, sid)
    assert rehydrated["called"] is True and rehydrated["history_len"] == 1
    assert after["state"] == "awaiting_reply"
    assert [m["speaker"] for m in after["messages"]] == ["therapist", "patient", "therapist"]


def test_health_reports_preflight_keys_and_nice_index(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert "ready" in body and isinstance(body["ready"], bool)
    assert set(body["modes"].keys()) == {"assessment", "treatment", "therapy"}
    assert "nice_index" in body and "ready" in body["nice_index"]
    assert body["nice_index"]["ready"] is True
