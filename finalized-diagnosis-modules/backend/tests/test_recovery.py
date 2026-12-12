"""A reply that was accepted (saved) but never processed, because the app stopped, is finished after restart without retyping."""
import uuid

from conftest import H, wait_for  # noqa: F401

from app import assessment_service, core, db, therapy_service


def make_patient(email):
    uid = db.new_id()
    db.run("INSERT INTO users(id, name, email, password_hash, role, age, created_at) VALUES(?,?,?,?,?,?,?)", uid, "Rae Stone", email, "x", "patient", 28, db.now())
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


def test_unexpected_crash_in_a_job_marks_the_item_failed_not_stuck(client, monkeypatch):
    p = make_patient("crash1@example.com")
    v = assessment_service.start(p)
    aid = v["assessment_id"]
    ad = core.adapter_for_assessment("fixture")
    monkeypatch.setattr(ad, "reply", lambda *a, **k: (_ for _ in ()).throw(ZeroDivisionError("boom")))
    assessment_service.submit(p, aid, v["question"]["question_id"], "I feel low.", None)
    after = wait_for(lambda: assessment_service.view(aid), lambda x: x["state"] != "processing")
    assert after["state"] == "failed" and "UNEXPECTED" in (after["error"] or "")
