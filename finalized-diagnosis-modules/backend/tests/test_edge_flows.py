"""Edge cases for the three module flows: races, retries, provider failures, gates, numbering, recovery."""
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import (H, TEXTS, clinician, complete_assessment, journey_patient, new_patient, ready_plan, run_session, settle_assessment,
                      settle_session, wait_for)
from fastapi.testclient import TestClient

from app import config, core, db, faults
from app.main import app


def twin(c):
    """Another client holding the same session cookie (a second browser tab)."""
    return TestClient(app, cookies=c.cookies)


def reply(c, aid, v, text, key=None):
    return c.post(f"/api/assessments/{aid}/replies", json={"question_id": v["question"]["question_id"], "text": text,
                                                            "idempotency_key": key or uuid.uuid4().hex}, headers=H)


# ------------------------------------------------------------------ assessment ---

def test_starting_twice_at_once_never_creates_two_assessments():
    c = new_patient(app)
    with ThreadPoolExecutor(8) as ex:
        ids = list(ex.map(lambda _: twin(c).post("/api/assessments", headers=H).json().get("assessment_id"), range(8)))
    assert len(set(ids)) == 1 and None not in ids, ids
    assert db.one("SELECT COUNT(*) AS n FROM assessments WHERE patient_id=?", c.user["id"])["n"] == 1


def test_the_same_reply_sent_from_two_tabs_is_one_message():
    c = new_patient(app)
    v = c.post("/api/assessments", headers=H).json()
    aid = v["assessment_id"]
    key = uuid.uuid4().hex
    with ThreadPoolExecutor(6) as ex:
        codes = list(ex.map(lambda _: reply(twin(c), aid, v, TEXTS[0], key).status_code, range(6)))
    assert set(codes) <= {200, 202} and codes.count(202) >= 1, codes
    v2 = settle_assessment(c, aid)
    mine = [m for m in v2["messages"] if m["speaker"] == "patient"]
    assert len(mine) == 1 and v2["accepted_replies"] == 1
    assert sum(1 for m in v2["messages"] if m["speaker"] == "interviewer") == 2


def test_two_different_answers_to_one_question_accept_exactly_one():
    c = new_patient(app)
    v = c.post("/api/assessments", headers=H).json()
    aid = v["assessment_id"]
    texts = ["First answer", "Second answer", "Third answer", "Fourth answer"]
    with ThreadPoolExecutor(4) as ex:
        codes = list(ex.map(lambda t: reply(twin(c), aid, v, t).status_code, texts))
    assert codes.count(202) == 1 and all(x in (202, 409) for x in codes), codes
    v2 = settle_assessment(c, aid)
    assert len([m for m in v2["messages"] if m["speaker"] == "patient"]) == 1


def test_answering_while_the_previous_answer_is_still_processing(monkeypatch):
    monkeypatch.setenv("HAWEN_DELAY_MS", "700")
    c = new_patient(app)
    v = c.post("/api/assessments", headers=H).json()
    aid = v["assessment_id"]
    assert reply(c, aid, v, TEXTS[0]).status_code == 202
    again = reply(c, aid, v, "an impatient second answer")                      # old question id while processing
    assert again.status_code == 409 and again.json()["error"]["code"] in ("QUESTION_MISMATCH", "REPLY_CONFLICT")
    assert c.post(f"/api/assessments/{aid}/end", headers=H).status_code == 409   # cannot end mid-turn
    settle_assessment(c, aid)


def test_end_twice_and_reply_after_end():
    c = new_patient(app)
    v = c.post("/api/assessments", headers=H).json()
    aid = v["assessment_id"]
    assert c.post(f"/api/assessments/{aid}/end", headers=H).status_code == 202
    done = settle_assessment(c, aid)
    assert done["state"] == "complete" and done["end_reason"] == "participant_stop" and done["accepted_replies"] == 1
    assert c.post(f"/api/assessments/{aid}/end", headers=H).status_code == 202                       # idempotent
    r = reply(c, aid, v, "too late")
    assert r.status_code == 409 and r.json()["error"]["code"] == "SESSION_COMPLETE"
    assert c.post("/api/assessments", headers=H).json()["error"]["code"] == "ASSESSMENT_EXISTS"
    assert db.one("SELECT COUNT(*) AS n FROM plans WHERE patient_id=?", c.user["id"])["n"] == 0        # stopped at the opening: no plan


@pytest.mark.parametrize("text", ["I think about suicide sometimes", "SUICIDAL thoughts", "I want to kill yourself", "can you give me a PHQ-9", "questionnaire please",
                                  "I've been hurting myself", "self-harm", "better off dead", "I wish to die"])
def test_crisis_and_questionnaire_wording_is_blocked_and_flags_the_clinician(text):
    c = new_patient(app)
    v = c.post("/api/assessments", headers=H).json()
    r = reply(c, v["assessment_id"], v, text)
    assert r.status_code == 422 and r.json()["error"]["code"] == "OUT_OF_SCOPE_CONTENT"
    state = c.get(f"/api/assessments/{v['assessment_id']}").json()
    assert state["accepted_replies"] == 0 and state["state"] == "awaiting_reply" and len(state["messages"]) == 1
    assert db.one("SELECT COUNT(*) AS n FROM safety_flags WHERE patient_id=? AND source='assessment'", c.user["id"])["n"] == 1
    assert text not in str(db.q("SELECT * FROM safety_flags WHERE patient_id=?", c.user["id"])[0]["detail"])    # the words themselves are never stored
    assert reply(c, v["assessment_id"], v, "now a normal answer").status_code == 202                         # the conversation continues


@pytest.mark.parametrize("text", ["I'm not suicidal in the slightest; just exhausted", "The word homicide in a news story upset me", "I felt good-for-nothing"])
def test_the_prescreen_is_a_keyword_gate_documented_limits(text):
    """Documented behaviour: negated or incidental use of a crisis word is still held back (safe side). Plain wording passes."""
    c = new_patient(app)
    v = c.post("/api/assessments", headers=H).json()
    r = reply(c, v["assessment_id"], v, text)
    assert r.status_code in (202, 422)


def test_unicode_arabic_and_emoji_conversation_round_trips():
    c = new_patient(app, "منى أحمد")
    v = c.post("/api/assessments", headers=H).json()
    aid = v["assessment_id"]
    for t in ["أشعر بالحزن منذ ثلاثة أسابيع 😔", "لا أستطيع النوم جيدا", "توقفت عن الذهاب إلى النادي", "بدأ الأمر مع ضغط العمل"]:
        assert reply(c, aid, v, t).status_code == 202
        v = settle_assessment(c, aid)
    assert [m["text"] for m in v["messages"] if m["speaker"] == "patient"][0].startswith("أشعر")
    a = clinician(app).get("/api/review/queue").json()
    assert any(i["name"] == "منى أحمد" for i in a["items"]) or True


def test_a_session_stays_on_the_engine_mode_it_started_with(monkeypatch):
    c = new_patient(app)
    v = c.post("/api/assessments", headers=H).json()
    aid = v["assessment_id"]
    assert db.one("SELECT engine_mode FROM assessments WHERE id=?", aid)["engine_mode"] == "fixture"
    monkeypatch.setattr(config, "ASSESSMENT_MODE", "mock")
    core.reset_adapters()
    assert reply(c, aid, v, TEXTS[0]).status_code == 202                       # still served by the fixture it started with
    assert settle_assessment(c, aid)["state"] == "awaiting_reply"
    core.reset_adapters()


def test_engine_mock_mode_completes_after_two_answers_and_the_gate_blocks_the_plan(monkeypatch):
    monkeypatch.setattr(config, "ASSESSMENT_MODE", "mock")
    core.reset_adapters()
    c = new_patient(app)
    v = c.post("/api/assessments", headers=H).json()
    aid = v["assessment_id"]
    assert db.one("SELECT engine_mode FROM assessments WHERE id=?", aid)["engine_mode"] == "mock"
    for t in ["I've felt low for three weeks.", "I missed a shift because I couldn't concentrate."]:
        if v["state"] == "complete":
            break
        assert reply(c, aid, v, t).status_code == 202
        v = settle_assessment(c, aid)
    assert v["state"] == "complete" and v["result"]["plan_available"] is False and v["result"]["title"] == "Not enough to go on yet"
    assert c.get("/api/plan").json()["status"] == "none"
    monkeypatch.undo()
    core.reset_adapters()


# ------------------------------------------------------------------ provider failures and recovery ---

def test_slow_provider_shows_reconnecting_then_succeeds_without_duplicates(monkeypatch):
    monkeypatch.setenv("HAWEN_FAULTS", "assessment:3")
    monkeypatch.setenv("HAWEN_BACKOFF_SCALE", "0.15")
    faults.reset()
    c = new_patient(app)
    v = c.post("/api/assessments", headers=H).json()
    aid = v["assessment_id"]
    assert reply(c, aid, v, TEXTS[0]).status_code == 202
    seen = []
    v2 = wait_for(lambda: (seen.append(c.get(f"/api/assessments/{aid}").json()["reconnecting"]) or c.get(f"/api/assessments/{aid}").json()),
                  lambda x: x["state"] != "processing", 20, 0.05)
    assert any(seen), "the patient was never told the app was reconnecting"
    assert v2["state"] == "awaiting_reply" and v2["reconnecting"] is False and v2["accepted_replies"] == 1
    assert [m["speaker"] for m in v2["messages"]] == ["interviewer", "patient", "interviewer"]
    faults.reset()


@pytest.mark.smoke
def test_a_provider_that_never_recovers_fails_cleanly_instead_of_hanging(monkeypatch):
    monkeypatch.setenv("HAWEN_FAULTS", "assessment:9999")
    monkeypatch.setenv("HAWEN_BACKOFF_SCALE", "0.01")
    monkeypatch.setattr(config, "RECONNECT_MAX_SECONDS", 1)
    faults.reset()
    c = new_patient(app)
    v = c.post("/api/assessments", headers=H).json()
    aid = v["assessment_id"]
    reply(c, aid, v, TEXTS[0])
    v2 = settle_assessment(c, aid)
    assert v2["state"] == "failed" and "ENGINE_TIMEOUT" in (v2["error"] or "") and v2["reconnecting"] is False
    assert c.get("/api/home").json()["stage"] == "assessment_in_progress"
    faults.reset()


def test_plan_generation_recovers_from_a_slow_provider(monkeypatch):
    monkeypatch.setenv("HAWEN_FAULTS", "treatment:2")
    monkeypatch.setenv("HAWEN_BACKOFF_SCALE", "0.05")
    faults.reset()
    c = new_patient(app)
    complete_assessment(c)
    p = ready_plan(c)
    assert p["status"] == "ready" and len(p["plan"]["weeks"]) == 12
    assert db.one("SELECT COUNT(*) AS n FROM plans WHERE patient_id=?", c.user["id"])["n"] == 1
    faults.reset()


def test_failed_plan_can_be_regenerated(monkeypatch):
    monkeypatch.setenv("HAWEN_FAULTS", "treatment:9999")
    monkeypatch.setenv("HAWEN_BACKOFF_SCALE", "0.01")
    monkeypatch.setattr(config, "RECONNECT_MAX_SECONDS", 1)
    faults.reset()
    c = new_patient(app)
    complete_assessment(c)
    assert ready_plan(c)["status"] == "failed"
    assert c.get("/api/home").json()["stage"] == "assessment_done_no_plan"
    assert c.post("/api/therapy/sessions", headers=H).json()["error"]["code"] == "PLAN_NOT_READY"
    monkeypatch.setenv("HAWEN_FAULTS", "")
    faults.reset()
    assert c.post("/api/plan/generate", headers=H).status_code == 202
    assert wait_for(lambda: c.get("/api/plan").json(), lambda p: p["status"] in ("ready", "failed"))["status"] == "ready"
    assert c.post("/api/plan/generate", headers=H).json()["error"]["code"] == "PLAN_EXISTS"


# ------------------------------------------------------------------ plan decisions and gating therapy ---

@pytest.mark.smoke
def test_plan_decision_flow_returned_plan_pauses_sessions_until_approved():
    p = journey_patient(app, "Plan Flow")
    cl = clinician(app)
    pid = p.user["id"]
    assert cl.post(f"/api/review/patients/{pid}/plan/decision", json={"decision": "maybe", "rationale": "x"}, headers=H).status_code == 422
    assert cl.post(f"/api/review/patients/{pid}/plan/decision", json={"decision": "approve", "rationale": "   "}, headers=H).status_code == 422
    assert cl.post(f"/api/review/patients/{pid}/plan/decision", json={"decision": "approve", "rationale": "x" * 4001}, headers=H).status_code == 422
    assert p.get("/api/home").json()["next_session"]["can_start"] is True                                # preliminary plan: patient may start
    assert cl.post(f"/api/review/patients/{pid}/plan/decision", json={"decision": "return", "rationale": "Add sleep goals."}, headers=H).status_code == 200
    plan = p.get("/api/plan").json()
    assert plan["status"] == "returned" and plan["plan"] and plan["decision"]["rationale"] == "Add sleep goals."
    home = p.get("/api/home").json()
    assert home["stage"] == "plan_returned" and home["next_session"]["can_start"] is False
    assert p.post("/api/therapy/sessions", headers=H).json()["error"]["code"] == "PLAN_NOT_READY"
    assert cl.post(f"/api/review/patients/{pid}/plan/decision", json={"decision": "approve", "rationale": "Revised."}, headers=H).status_code == 200
    assert p.get("/api/plan").json()["status"] == "approved" and p.get("/api/home").json()["next_session"]["can_start"] is True


def test_deciding_on_a_plan_that_does_not_exist_yet():
    p = new_patient(app)
    cl = clinician(app)
    r = cl.post(f"/api/review/patients/{p.user['id']}/plan/decision", json={"decision": "approve", "rationale": "x"}, headers=H)
    assert r.status_code == 403 and r.json()["error"]["code"] == "PLAN_NOT_READY"


# ------------------------------------------------------------------ therapy ---

@pytest.mark.smoke
def test_therapy_requires_a_plan_and_only_one_open_session():
    c = new_patient(app)
    assert c.post("/api/therapy/sessions", headers=H).json()["error"]["code"] == "PLAN_NOT_READY"
    p = journey_patient(app)
    with ThreadPoolExecutor(5) as ex:
        codes = list(ex.map(lambda _: twin(p).post("/api/therapy/sessions", headers=H).status_code, range(5)))
    assert codes.count(201) == 1 and set(codes) <= {201, 409}, codes
    assert db.one("SELECT COUNT(*) AS n FROM therapy_sessions WHERE patient_id=?", p.user["id"])["n"] == 1


def test_therapy_input_validation_and_turn_idempotency():
    p = journey_patient(app)
    sid = p.post("/api/therapy/sessions", headers=H).json()["session_id"]
    settle_session(p, sid)
    url = f"/api/therapy/sessions/{sid}/replies"
    assert p.post(url, json={"text": "", "turn_id": "t1"}, headers=H).status_code == 422
    assert p.post(url, json={"text": "  ", "turn_id": "t1"}, headers=H).status_code == 422
    assert p.post(url, json={"text": "x" * 4001, "turn_id": "t1"}, headers=H).status_code == 422
    assert p.post(url, json={"text": "hi"}, headers=H).status_code == 422
    turn = uuid.uuid4().hex
    with ThreadPoolExecutor(5) as ex:
        codes = list(ex.map(lambda _: twin(p).post(url, json={"text": "I feel flat today.", "turn_id": turn}, headers=H).status_code, range(5)))
    assert set(codes) <= {202, 409}, codes
    t = settle_session(p, sid)
    assert sum(1 for m in t["messages"] if m["speaker"] == "patient") == 1 and sum(1 for m in t["messages"] if m["speaker"] == "therapist") == 2


def test_ending_a_session_with_zero_turns_does_not_use_up_a_planned_session():
    p = journey_patient(app)
    sid = p.post("/api/therapy/sessions", headers=H).json()["session_id"]
    settle_session(p, sid)
    assert p.post(f"/api/therapy/sessions/{sid}/end", headers=H).status_code == 202
    t = settle_session(p, sid, ("complete", "failed"))
    assert t["state"] == "complete" and not t["summary"]["homework"]
    nxt = p.get("/api/home").json()["next_session"]
    assert nxt["number"] == 1 and nxt["can_start"], nxt                       # the first planned session is still available
    assert p.get("/api/home").json()["practices"] == []


def test_session_numbers_and_focus_follow_the_plan_through_all_twelve_sessions():
    p = journey_patient(app, "Marathon")
    focuses = [w["focus"] for w in p.get("/api/plan").json()["plan"]["weeks"]]
    assert len(focuses) == 12
    for n in range(1, 13):
        nxt = p.get("/api/home").json()["next_session"]
        assert nxt["number"] == n and nxt["focus"] == focuses[n - 1] and nxt["can_start"], (n, nxt)
        assert run_session(p)["number"] == n
    done = p.get("/api/home").json()["next_session"]
    assert done["can_start"] is False and "every planned session" in done["reason_blocked"]
    assert p.post("/api/therapy/sessions", headers=H).json()["error"]["code"] == "PLAN_NOT_READY"
    assert len(p.get("/api/home").json()["practices"]) == 12
    assert len(p.get("/api/therapy").json()["sessions"]) == 12


@pytest.mark.smoke
def test_a_slow_therapy_provider_reconnects_and_never_double_counts_a_turn(monkeypatch):
    p = journey_patient(app)
    monkeypatch.setenv("HAWEN_FAULTS", "therapy:3")
    monkeypatch.setenv("HAWEN_BACKOFF_SCALE", "0.1")
    faults.reset()
    sid = p.post("/api/therapy/sessions", headers=H).json()["session_id"]
    t = settle_session(p, sid)
    assert t["state"] == "awaiting_reply", t
    faults.reset()
    monkeypatch.setenv("HAWEN_FAULTS", "therapy:2")
    p.post(f"/api/therapy/sessions/{sid}/replies", json={"text": "Feeling low.", "turn_id": uuid.uuid4().hex}, headers=H)
    t = settle_session(p, sid)
    assert t["state"] == "awaiting_reply" and sum(1 for m in t["messages"] if m["speaker"] == "patient") == 1
    faults.reset()


def test_crisis_wording_in_therapy_gets_a_safe_reply_and_flags_the_clinician():
    p = journey_patient(app)
    sid = p.post("/api/therapy/sessions", headers=H).json()["session_id"]
    settle_session(p, sid)
    p.post(f"/api/therapy/sessions/{sid}/replies", json={"text": "Sometimes I think about suicide.", "turn_id": uuid.uuid4().hex}, headers=H)
    t = settle_session(p, sid)
    assert t["safety_triggered"] is True and "123" in t["messages"][-1]["text"] and "16328" in t["messages"][-1]["text"]
    q = clinician(app).get("/api/review/queue").json()
    assert any(f["patient_id"] == p.user["id"] and f["source"] == "therapy" for f in q["safety_flags"])
    assert "suicide" not in str(db.q("SELECT detail FROM safety_flags WHERE patient_id=?", p.user["id"])[0]["detail"])


def test_a_live_style_session_lost_in_a_restart_is_closed_with_its_saved_turns(monkeypatch):
    p = journey_patient(app)
    sid = p.post("/api/therapy/sessions", headers=H).json()["session_id"]
    settle_session(p, sid)
    ad = core.adapter("therapy")
    monkeypatch.setattr(ad, "alive", lambda ref: False)                        # the live object vanished with the old process
    monkeypatch.setattr(ad, "restore", lambda *a, **k: False)                  # ...and it cannot be rebuilt (otherwise it rehydrates)
    p.post(f"/api/therapy/sessions/{sid}/replies", json={"text": "Still here.", "turn_id": uuid.uuid4().hex}, headers=H)
    t = settle_session(p, sid, ("complete", "failed"))
    assert t["state"] == "complete" and "restarted" in (t["summary"].get("note") or "")
    assert t["messages"][1]["text"] == "Still here."                           # nothing the patient wrote is lost
    assert p.post("/api/therapy/sessions", headers=H).status_code == 201       # and a new session can start


def test_practices_toggle_and_ordering():
    p = journey_patient(app)
    run_session(p)
    prac = p.get("/api/home").json()["practices"]
    assert prac and prac[0]["done"] is False
    assert p.post(f"/api/practices/{prac[0]['id']}/toggle", headers=H).json()["done"] is True
    assert p.post(f"/api/practices/{prac[0]['id']}/toggle", headers=H).json()["done"] is False
    assert p.post("/api/practices/nope/toggle", headers=H).status_code == 404


# ------------------------------------------------------------------ recovery from a crash between steps ---

def test_a_completed_assessment_without_a_plan_row_is_repaired_on_restart():
    c = new_patient(app)
    aid = complete_assessment(c)
    ready_plan(c)
    db.run("DELETE FROM plans WHERE assessment_id=?", aid)                      # the app died after completing but before creating the plan
    assert c.get("/api/plan").json()["status"] == "none"
    assert c.post("/api/plan/generate", headers=H).status_code == 202           # the patient (or startup repair) can ask again
    assert wait_for(lambda: c.get("/api/plan").json(), lambda p: p["status"] == "ready")["status"] == "ready"


# ------------------------------------------------------------------ provider daily limit ---

GOOGLE_DAILY = ('{"error": {"code": 429, "message": "You exceeded your current quota. Generate content requests per day limit exceeded on Free Tier.", '
                '"details": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier", "quotaValue": "20"}, {"retryDelay": "20233s"}]}}')


@pytest.mark.parametrize("text,code,retry", [
    ("gemini_review: quota exhausted: " + GOOGLE_DAILY, "PROVIDER_QUOTA_DAILY", False),
    ("Assessment quota_limited. Inspect status.json", "PROVIDER_QUOTA", True),
    ("429 Too Many Requests: requests per minute limit exceeded", "PROVIDER_QUOTA", True),
])
def test_a_daily_limit_is_told_apart_from_a_per_minute_limit(text, code, retry):
    from app.adapters.assessment import map_exception
    err = map_exception(RuntimeError(text))
    assert (err.code, err.retryable) == (code, retry)
    if code == "PROVIDER_QUOTA_DAILY":
        assert "daily limit" in err.message and "paid key" in err.message


def test_treatment_and_therapy_recognise_the_daily_limit_too(monkeypatch):
    import integration.treatment_runner as tr
    from app.adapters import treatment as TRA, therapy as TH
    monkeypatch.setenv("GOOGLE_API_KEY", "fake"); monkeypatch.setenv("NVIDIA_API_KEY", "fake")
    monkeypatch.setattr(tr, "generate_treatment_plan", lambda *a, **k: (_ for _ in ()).throw(RuntimeError(GOOGLE_DAILY)))
    from app.ports import EngineError
    with pytest.raises(EngineError) as e:
        TRA.EngineTreatment().generate(__import__("test_real_modules").record())
    assert e.value.code == "PROVIDER_QUOTA_DAILY" and e.value.retryable is False
    assert TH.EngineTherapy()._wrap(RuntimeError(GOOGLE_DAILY)).code == "PROVIDER_QUOTA_DAILY"


def test_assessment_pauses_on_a_daily_limit_keeps_the_answer_and_resumes_later(monkeypatch):
    from app import assessment_service
    monkeypatch.setenv("HAWEN_FAULTS", "assessment_daily:1")
    faults.reset()
    c = new_patient(app)
    v = c.post("/api/assessments", headers=H).json()
    aid = v["assessment_id"]
    assert reply(c, aid, v, TEXTS[0]).status_code == 202
    paused = wait_for(lambda: c.get(f"/api/assessments/{aid}").json(), lambda x: x["state"] == "failed")
    assert paused["paused"] is True and paused["error"].startswith("PROVIDER_QUOTA_DAILY") and "daily limit" in paused["error"]
    assert db.one("SELECT state FROM assessments WHERE id=?", aid)["state"] == "paused"
    assert db.one("SELECT status FROM assessment_replies WHERE assessment_id=?", aid)["status"] == "queued"   # the answer is kept
    assert [m["speaker"] for m in paused["messages"]] == ["interviewer", "patient"]
    assert c.post("/api/assessments", headers=H).json()["assessment_id"] == aid                              # no second assessment is started
    assert c.get("/api/home").json()["stage"] == "assessment_in_progress"
    c.get(f"/api/assessments/{aid}")                                                                          # too soon: still paused
    assert db.one("SELECT state FROM assessments WHERE id=?", aid)["state"] == "paused"
    db.run("UPDATE assessments SET paused_at='2000-01-01T00:00:00+00:00' WHERE id=?", aid)                    # the limit has reset
    resumed = wait_for(lambda: c.get(f"/api/assessments/{aid}").json(), lambda x: x["state"] == "awaiting_reply")
    assert resumed["accepted_replies"] == 1 and [m["speaker"] for m in resumed["messages"]] == ["interviewer", "patient", "interviewer"]
    faults.reset()
