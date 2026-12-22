"""Clinician workspace backend tests aligned with the Haven clinician frontend and API contract."""
import pytest
from conftest import H, STRONG, clinician, complete_assessment, journey_patient, new_patient, run_session
from fastapi.testclient import TestClient

from app import db, security
from app.main import app


def test_queue_includes_safety_flag_fields_and_recent_activity():
    p = journey_patient(app, "Queue Quinn")
    p.post("/api/checkins", json={"answers": [1, 1, 1, 1, 1, 2, 1, 1, 1, 1]}, headers=H)
    cl = clinician(app)
    pid = p.user["id"]

    q = cl.get("/api/review/queue").json()
    assert q["due"] >= 2
    assert any(i["patient_id"] == pid and i["kind"] == "assessment" and i.get("assessment_id") for i in q["items"])
    assert any(i["patient_id"] == pid and i["kind"] == "plan" for i in q["items"])

    flag = next(f for f in q["safety_flags"] if f["patient_id"] == pid)
    assert flag["name"] == "Queue Quinn"
    assert flag["patient_name"] == "Queue Quinn"
    assert flag["source"] == "core10_item6"
    assert "detail" in flag and flag["detail"]

    aid = next(i["assessment_id"] for i in q["items"] if i["patient_id"] == pid and i["kind"] == "assessment")
    assert cl.post(f"/api/review/assessments/{aid}/request-info", json={"note": "Clarify duration."}, headers=H).status_code == 200
    assert cl.post(f"/api/review/assessments/{aid}/outcome", json={"outcome": "provisional_confirmed", "interpretation": "Clear pattern."}, headers=H).status_code == 200
    assert cl.post(f"/api/review/patients/{pid}/plan/decision", json={"decision": "approved", "rationale": "Matches findings."}, headers=H).status_code == 200
    assert cl.post(f"/api/review/patients/{pid}/progress/decision", json={"decision": "followup", "note": "Check in next week."}, headers=H).status_code == 200
    assert cl.post(f"/api/review/safety/{flag['id']}/handled", headers=H).status_code == 200

    q2 = cl.get("/api/review/queue").json()
    assert all(f["id"] != flag["id"] for f in q2["safety_flags"])
    assert all(i["patient_id"] != pid for i in q2["items"])
    recent_texts = [r["text"] for r in q2["recent"]]
    assert any("Queue Quinn · Safety alert handled" in t for t in recent_texts)
    assert any("Queue Quinn · Progress reviewed (follow-up)" in t for t in recent_texts)
    assert any("Queue Quinn · Treatment plan approved" in t for t in recent_texts)
    assert any("Queue Quinn · Assessment reviewed" in t for t in recent_texts)
    assert any("Queue Quinn · Clarification requested" in t for t in recent_texts)

    # Queue recent activity must remain resilient after a patient deletes their account.
    assert p.post("/api/me/delete", json={"password": STRONG}, headers=H).json() == {"deleted": True}
    q3 = cl.get("/api/review/queue").json()
    assert isinstance(q3["recent"], list) and len(q3["recent"]) > 0


def test_assigned_patients_metadata_filter_and_search():
    p1 = journey_patient(app, "Amira Hassan")
    p2 = new_patient(app, "Omar Nabil", email="omar.special@example.com")
    cl = clinician(app)

    all_rows = cl.get("/api/review/patients").json()["patients"]
    amira = next(r for r in all_rows if r["patient_id"] == p1.user["id"])
    omar = next(r for r in all_rows if r["patient_id"] == p2.user["id"])

    assert amira["id"] == amira["patient_id"] == p1.user["id"]
    assert amira["email"] == p1.email
    assert amira["age"] == 30
    assert amira["assessment_state"] == "complete"
    assert amira["plan_status"] == "ready"
    assert amira["kind"] == "assessment"

    assert omar["id"] == p2.user["id"]
    assert omar["email"] == "omar.special@example.com"
    assert omar["assessment_state"] is None
    assert omar["plan_status"] == "none"
    assert omar["kind"] == "assessment"

    # After reviewing Amira's assessment, she moves to the plan queue kind.
    amira_aid = cl.get(f"/api/review/patients/{p1.user['id']}").json()["assessment"]["id"]
    assert cl.post(f"/api/review/assessments/{amira_aid}/outcome", json={"outcome": "agree", "interpretation": "Ok"}, headers=H).status_code == 200
    amira_after = next(r for r in cl.get("/api/review/patients").json()["patients"] if r["patient_id"] == p1.user["id"])
    assert amira_after["kind"] == "plan"

    by_name = cl.get("/api/review/patients?search=amira").json()["patients"]
    assert [r["id"] for r in by_name] == [p1.user["id"]]

    by_email = cl.get("/api/review/patients?search=OMAR.SPECIAL").json()["patients"]
    assert [r["id"] for r in by_email] == [p2.user["id"]]

    plan_only = cl.get("/api/review/patients?filter=plan").json()["patients"]
    assert any(r["id"] == p1.user["id"] for r in plan_only)
    assert all(r["id"] != p2.user["id"] for r in plan_only)

    assessment_only = cl.get("/api/review/patients?filter=assessment").json()["patients"]
    assert any(r["id"] == p2.user["id"] for r in assessment_only)
    assert all(r["id"] != p1.user["id"] for r in assessment_only)


def test_case_overview_exposes_top_level_summaries_and_sections():
    p = journey_patient(app, "Case Clara")
    run_session(p)
    cl = clinician(app)
    detail = cl.get(f"/api/review/patients/{p.user['id']}").json()

    assert detail["patient"]["email"] == p.email
    assert detail["assessment"]["state"] == "complete"
    assert detail["assessment"]["id"]
    assert detail["plan"]["status"] == "ready"
    assert len(detail["sessions"]) == 1
    assert detail["sessions"][0]["number"] == 1
    assert {s["key"] for s in detail["sections"]} == {"assessment", "plan", "sessions"}


@pytest.mark.parametrize(
    "outcome",
    ["agree", "amend", "insufficient_evidence", "provisional_confirmed", "out_of_scope", "no_disorder"],
)
def test_assessment_review_fields_and_supported_outcomes(outcome):
    p = new_patient(app, f"Outcome {outcome}")
    aid = complete_assessment(p)
    cl = clinician(app)

    res = cl.post(f"/api/review/assessments/{aid}/outcome", json={"outcome": outcome, "interpretation": "Note."}, headers=H)
    assert res.status_code == 200
    assert res.json() == {"outcome": outcome, "interpretation": "Note."}

    view = cl.get(f"/api/review/assessments/{aid}").json()
    assert view["id"] == aid
    assert view["patient"]["email"] == p.email
    assert view["handoff"]["assessment"]["primary_label"]
    assert view["messages"] == view["transcript"] and len(view["messages"]) > 0
    assert view["closing_text"]
    assert view["clinician_interpretation"] == "Note."
    assert view["outcome"]["state"] == outcome


def test_assessment_outcome_and_request_info_validation():
    p = new_patient(app, "Info Irene")
    aid = complete_assessment(p)
    cl = clinician(app)

    assert cl.post(f"/api/review/assessments/{aid}/outcome", json={"outcome": "invalid_choice", "interpretation": ""}, headers=H).status_code == 422
    assert cl.post(f"/api/review/assessments/{aid}/request-info", json={"note": "   "}, headers=H).status_code == 422

    r = cl.post(f"/api/review/assessments/{aid}/request-info", json={"note": "How long has sleep been disrupted?"}, headers=H)
    assert r.status_code == 200
    assert r.json() == {"ok": True, "info_request": "How long has sleep been disrupted?"}

    assert cl.get(f"/api/review/assessments/{aid}").json()["info_request"] == "How long has sleep been disrupted?"
    assert cl.get(f"/api/review/assessments/{aid}").json()["outcome"]["info_request"] == "How long has sleep been disrupted?"
    assert p.get(f"/api/assessments/{aid}").json()["info_request"] == "How long has sleep been disrupted?"


def test_plan_review_accepts_ui_and_legacy_decisions_and_exposes_summary():
    p = journey_patient(app, "Plan Priya")
    cl = clinician(app)
    pid = p.user["id"]

    plan = cl.get(f"/api/review/patients/{pid}/plan").json()
    assert plan["summary"]
    assert plan["rationale"] is None

    assert cl.post(f"/api/review/patients/{pid}/plan/decision", json={"decision": "approved", "rationale": "   "}, headers=H).status_code == 422
    assert cl.post(f"/api/review/patients/{pid}/plan/decision", json={"decision": "bogus", "rationale": "ok"}, headers=H).status_code == 422

    r_ret = cl.post(f"/api/review/patients/{pid}/plan/decision", json={"decision": "returned", "rationale": "Adjust pacing."}, headers=H)
    assert r_ret.status_code == 200
    assert r_ret.json() == {"decision": "returned", "rationale": "Adjust pacing."}
    assert cl.get(f"/api/review/patients/{pid}/plan").json()["rationale"] == "Adjust pacing."

    r_app = cl.post(f"/api/review/patients/{pid}/plan/decision", json={"decision": "approved", "rationale": "Ready to proceed."}, headers=H)
    assert r_app.status_code == 200
    assert r_app.json() == {"decision": "approved", "rationale": "Ready to proceed."}
    assert p.get("/api/plan").json()["status"] == "approved"


def test_progress_and_session_detail_include_feedback_and_ui_decisions():
    p = journey_patient(app, "Progress Paul")
    sid = run_session(p)["session_id"]
    cl = clinician(app)
    pid = p.user["id"]

    # Before feedback is submitted, session detail returns feedback=None
    assert cl.get(f"/api/review/sessions/{sid}").json()["feedback"] is None

    assert p.post(f"/api/therapy/sessions/{sid}/feedback", json={"rating": 5, "note": "Very helpful."}, headers=H).status_code == 200
    assert p.post("/api/checkins", json={"answers": [2, 2, 2, 2, 2, 0, 2, 2, 2, 2]}, headers=H).status_code == 200

    # After feedback, session detail includes it
    sd = cl.get(f"/api/review/sessions/{sid}").json()
    assert sd["feedback"]["rating"] == 5
    assert sd["feedback"]["note"] == "Very helpful."
    assert sd["feedback"]["at"]

    prog = cl.get(f"/api/review/patients/{pid}/progress").json()
    assert len(prog["sessions"]) == 1
    assert prog["sessions"][0]["session_id"] == sid
    assert prog["sessions"][0]["feedback"]["rating"] == 5
    assert len(prog["checkins"]) == 1
    assert prog["checkins"][0]["score"] == prog["checkins"][0]["total"]
    assert prog["checkins"][0]["created_at"] == prog["checkins"][0]["at"]

    # Patient progress must never expose raw score keys
    patient_prog = p.get("/api/progress").json()
    assert "score" not in str(patient_prog).lower()

    for decision in ("continue", "adjust", "followup", "approve"):
        res = cl.post(f"/api/review/patients/{pid}/progress/decision", json={"decision": decision, "note": f"Note {decision}"}, headers=H)
        assert res.status_code == 200 and res.json() == {"decision": decision}

    assert cl.post(f"/api/review/patients/{pid}/progress/decision", json={"decision": "escalate", "note": ""}, headers=H).status_code == 422
    assert cl.post(f"/api/review/patients/{pid}/progress/decision", json={"decision": "invalid", "note": "x"}, headers=H).status_code == 422


def test_clinician_rbac_csrf_and_isolation():
    p = new_patient(app, "Isolated Ivy")
    aid = complete_assessment(p)
    pid = p.user["id"]

    # Patient cannot access clinician routes
    assert p.get("/api/review/queue").status_code == 403
    assert p.get(f"/api/review/patients/{pid}").status_code == 403

    # Clinician missing CSRF header on POST is blocked
    cl = clinician(app)
    assert cl.post(f"/api/review/assessments/{aid}/outcome", json={"outcome": "agree", "interpretation": "x"}).status_code == 403

    # Unassigned clinician gets 404
    other_id = db.new_id()
    db.run(
        "INSERT INTO users(id, name, email, password_hash, role, age, created_at) VALUES(?,?,?,?,?,?,?)",
        other_id, "Dr Two", f"drtwo_{other_id[:6]}@hawen.demo", security.hash_password("Clinician-demo-2"), "clinician", None, db.now(),
    )
    other_cl = TestClient(app)
    assert other_cl.post("/api/auth/login", json={"email": f"drtwo_{other_id[:6]}@hawen.demo", "password": "Clinician-demo-2"}, headers=H).status_code == 200
    assert other_cl.get(f"/api/review/patients/{pid}").status_code == 404
    assert other_cl.get(f"/api/review/assessments/{aid}").status_code == 404
    assert other_cl.post(f"/api/review/assessments/{aid}/request-info", json={"note": "hi"}, headers=H).status_code == 404
    assert p.post("/api/me/delete", json={"password": STRONG}, headers=H).status_code == 200


@pytest.fixture(autouse=True, scope="module")
def _cleanup_clinician_test_patients():
    before = {r["id"] for r in db.q("SELECT id FROM users WHERE role='patient'")}
    yield
    from app import care_service
    for r in db.q("SELECT id FROM users WHERE role='patient'"):
        if r["id"] not in before:
            care_service.delete_account({"id": r["id"]})


NEXT_STEPS_PLAN = """Client Name: Patient0
DOB: N/A
Age: 25
Date: 2026-12-20
Diagnosis: Major depressive disorder, single episode (MDD_SINGLE)

Status: PROVISIONAL DRAFT — FOR QUALIFIED CLINICIAN REVIEW ONLY

Clinical Information Gaps:
- Suicide and self-harm risk assessment (not documented).
- Thorough evaluation of substance use history.

Clinical Formulation & Pathway:
Acute depressive symptoms linked to a recent relational stressor; clarify differential diagnosis first [G2].

Goal: Reduce depressive symptom severity and improve emotional regulation.

Objectives & Interventions:
Objective 1: Ensure patient safety and clarify diagnostic etiology.
    Intervention 1-1: Conduct a direct clinician-led risk assessment [G3].

Monitoring and Reassessment:
- Monitor sleep and appetite regularly.

Safety, Privacy, and Escalation Considerations:
- Mandatory clinician-led suicide/self-harm risk assessment is required immediately [G3].

### NEXT-STEPS & REVIEW PLAN
- Immediate: Clinician-led risk assessment and substance use evaluation [G3].
- Following Assessment: Diagnostic review to confirm MDD or Adjustment Disorder [G2].
- Ongoing: Monitor sleep, appetite, and concentration.
"""


def test_next_steps_plan_parses_saves_ready_and_blocks_sessions(monkeypatch):
    from app import core, plan_service, plan_text, therapy_service
    from app.ports import PlanResult

    parsed = plan_text.parse(NEXT_STEPS_PLAN)
    assert parsed["weeks"] == []
    assert len(parsed["next_steps"]) == 3
    assert parsed["next_steps"][0]["phase"] == "Immediate"
    assert "[G3]" in parsed["next_steps"][0]["text"]
    assert plan_text.has_plan_content(parsed) is True

    pv = plan_text.patient_view(parsed)
    assert len(pv["next_steps"]) == 3
    assert "[G" not in str(pv["next_steps"])

    from conftest import ready_plan
    p = new_patient(app, "Next Steps Pat")
    aid = complete_assessment(p)
    assert ready_plan(p)["status"] == "ready"
    pid = p.user["id"]

    class FakeNextStepsAdapter:
        mode = "live"
        calls = 0

        def generate(self, record):
            self.calls += 1
            return PlanResult(raw_text=NEXT_STEPS_PLAN, mode="live")

    fake = FakeNextStepsAdapter()
    monkeypatch.setattr(core, "adapter", lambda name: fake if name == "treatment" else core.adapter_for_assessment("fixture"))

    plan_id = db.one("SELECT id FROM plans WHERE assessment_id=?", aid)["id"]
    db.run("UPDATE plans SET status='generating', raw_text=NULL, error=NULL WHERE id=?", plan_id)
    plan_service.run(plan_id)
    assert fake.calls == 1
    row = db.one("SELECT status, error FROM plans WHERE id=?", plan_id)
    assert row["status"] == "ready" and row["error"] is None

    nxt = therapy_service.next_session(pid)
    assert nxt["can_start"] is False
    assert "next-steps plan" in nxt["reason_blocked"]

    # Once the clinician approves the next-steps plan, therapy sessions unlock.
    cl = clinician(app)
    res = cl.post(f"/api/review/patients/{pid}/plan/decision", json={"decision": "approved", "rationale": "Reviewed and cleared to begin."}, headers=H)
    assert res.status_code == 200
    nxt_approved = therapy_service.next_session(pid)
    assert nxt_approved["can_start"] is True
    assert nxt_approved["number"] == 1
    assert nxt_approved["focus"] == "Immediate"
    started = p.post("/api/therapy/sessions", headers=H)
    assert started.status_code == 201, started.text

    # A plan with neither weeks nor next_steps must still fail.
    class EmptyAdapter:
        mode = "live"

        def generate(self, record):
            return PlanResult(raw_text="Client Name: X\nGoal: Nothing else here.", mode="live")

    monkeypatch.setattr(core, "adapter", lambda name: EmptyAdapter())
    db.run("UPDATE plans SET status='generating', raw_text=NULL, error=NULL WHERE id=?", plan_id)
    plan_service.run(plan_id)
    row_empty = db.one("SELECT status, error FROM plans WHERE id=?", plan_id)
    assert row_empty["status"] == "failed"
    assert row_empty["error"] == "The plan had no weekly timeline or next-steps plan."


def test_monitoring_overview_and_session_reasoning():
    p = journey_patient(app, "Monitor Maya")
    sid = run_session(p)["session_id"]
    cl = clinician(app)
    pid = p.user["id"]

    overview = cl.get("/api/review/monitoring")
    assert overview.status_code == 200
    body = overview.json()
    assert body["summary"]["total_patients"] >= 1
    patient_entry = next(item for item in body["patients"] if item["id"] == pid)
    labels = [s["label"] for s in patient_entry["sessions"]]
    assert "Assessment" in labels
    assert "Therapy Session 1" in labels

    assessment_session = next(s for s in patient_entry["sessions"] if s["kind"] == "assessment")
    therapy_session = next(s for s in patient_entry["sessions"] if s["kind"] == "therapy" and s["id"] == sid)

    assessment_detail = cl.get(f"/api/review/monitoring/sessions/assessment/{assessment_session['id']}").json()
    ai_assessment_msgs = [m for m in assessment_detail["messages"] if m["speaker"] == "interviewer"]
    assert len(ai_assessment_msgs) >= 2
    assert ai_assessment_msgs[0]["reasoning"]["stage"] == "opening"
    assert ai_assessment_msgs[0]["reasoning"]["reason"]

    therapy_detail = cl.get(f"/api/review/monitoring/sessions/therapy/{therapy_session['id']}").json()
    ai_therapy_msgs = [m for m in therapy_detail["messages"] if m["speaker"] == "therapist"]
    assert len(ai_therapy_msgs) >= 2
    assert ai_therapy_msgs[0]["reasoning"]["stage"] == "session_start"
    assert ai_therapy_msgs[1]["reasoning"]["next_action"]

    # Patient-facing endpoints must never leak AI reasoning traces.
    patient_assessment = p.get(f"/api/assessments/{assessment_session['id']}").json()
    assert "reasoning" not in str(patient_assessment).lower()
    patient_therapy = p.get(f"/api/therapy/sessions/{sid}").json()
    assert "reasoning" not in str(patient_therapy).lower()


def test_clinician_therapy_intervention_live_chat_and_release():
    from conftest import settle_session
    p = journey_patient(app, "Intervene Ian")
    started = p.post("/api/therapy/sessions", headers=H).json()
    sid = started["session_id"]
    settle_session(p, sid, states=("awaiting_reply",))

    cl = clinician(app)
    # Sending a message before intervening must be rejected.
    assert cl.post(
        f"/api/review/monitoring/sessions/therapy/{sid}/message",
        json={"text": "Hello"},
        headers=H,
    ).status_code in (400, 409, 422)

    # Clinician intervenes and sends a direct message.
    taken = cl.post(
        f"/api/review/monitoring/sessions/therapy/{sid}/intervene",
        json={"message": "Hi Ian, Dr. Wells stepping in directly."},
        headers=H,
    )
    assert taken.status_code == 200
    assert taken.json()["clinician_intervening"] is True

    # Patient sees clinician takeover banner & message immediately.
    patient_view = p.get(f"/api/therapy/sessions/{sid}").json()
    assert patient_view["clinician_intervening"] is True
    assert patient_view["intervening_clinician_name"]
    assert patient_view["messages"][-1]["speaker"] == "clinician"
    assert "stepping in directly" in patient_view["messages"][-1]["text"]

    # While clinician is active, patient reply is saved directly without triggering AI.
    replied = p.post(
        f"/api/therapy/sessions/{sid}/replies",
        json={"text": "Thank you doctor, I appreciate it.", "turn_id": "turn_int_1"},
        headers=H,
    )
    assert replied.status_code == 202
    assert replied.json()["state"] == "awaiting_reply"
    assert replied.json()["messages"][-1]["speaker"] == "patient"

    # Clinician sends follow-up message.
    sent = cl.post(
        f"/api/review/monitoring/sessions/therapy/{sid}/message",
        json={"text": "Let us pause and make a quick safety plan together."},
        headers=H,
    )
    assert sent.status_code == 200
    assert sent.json()["messages"][-1]["speaker"] == "clinician"

    # Hand session back to AI; patient reply should trigger AI therapist normally again.
    released = cl.post(f"/api/review/monitoring/sessions/therapy/{sid}/release", headers=H)
    assert released.status_code == 200
    assert released.json()["clinician_intervening"] is False

    resumed = p.post(
        f"/api/therapy/sessions/{sid}/replies",
        json={"text": "I feel a bit calmer now and want to continue.", "turn_id": "turn_after_rel"},
        headers=H,
    )
    assert resumed.status_code == 202
    after_ai = settle_session(p, sid, states=("awaiting_reply",))
    assert after_ai["messages"][-1]["speaker"] == "therapist"


def test_clinician_assessment_intervention_handles_severe_case_and_release():
    p = new_patient(app, "Severe Sam")
    started = p.post("/api/assessments", headers=H).json()
    aid = started["assessment_id"]
    cl = clinician(app)

    taken = cl.post(
        f"/api/review/monitoring/sessions/assessment/{aid}/intervene",
        json={"message": "I'm a clinician joining live to check in on you."},
        headers=H,
    )
    assert taken.status_code == 200
    assert taken.json()["clinician_intervening"] is True

    # Even crisis wording should be flagged (not blocked with OUT_OF_SCOPE_CONTENT) while clinician is talking directly.
    replied = p.post(
        f"/api/assessments/{aid}/replies",
        json={"question_id": "clinician_chat", "text": "I feel like I want to die today.", "idempotency_key": "sev1"},
        headers=H,
    )
    assert replied.status_code == 202
    assert replied.json()["clinician_intervening"] is True
    assert replied.json()["messages"][-1]["speaker"] == "patient"

    overview = cl.get("/api/review/monitoring").json()
    sam_entry = next(item for item in overview["patients"] if item["id"] == p.user["id"])
    assert sam_entry["severity"] == "severe"
    assert len(sam_entry["open_safety_flags"]) >= 1

    released = cl.post(f"/api/review/monitoring/sessions/assessment/{aid}/release", headers=H)
    assert released.status_code == 200
    assert released.json()["clinician_intervening"] is False


def test_monitoring_access_control():
    p = new_patient(app, "Private Pete")
    started = p.post("/api/assessments", headers=H).json()
    aid = started["assessment_id"]

    # Patients cannot access monitoring endpoints.
    assert p.get("/api/review/monitoring").status_code == 403
    assert p.get(f"/api/review/monitoring/sessions/assessment/{aid}").status_code == 403

    # Unassigned clinician cannot view or intervene in another clinician's patient.
    other_email = "other.monitor.clinician@hawen.demo"
    if not db.one("SELECT 1 FROM users WHERE email=?", other_email):
        db.run(
            "INSERT INTO users(id, name, email, password_hash, role, age, created_at) VALUES(?,?,?,?,?,?,?)",
            db.new_id(), "Other Clinician", other_email, security.hash_password(STRONG), "clinician", None, db.now(),
        )
    other_client = TestClient(app)
    assert other_client.post("/api/auth/login", json={"email": other_email, "password": STRONG}, headers=H).status_code == 200
    assert other_client.get(f"/api/review/monitoring/sessions/assessment/{aid}").status_code == 404
    assert other_client.post(f"/api/review/monitoring/sessions/assessment/{aid}/intervene", json={"message": ""}, headers=H).status_code == 404


def test_clinician_can_end_monitored_assessment_and_therapy_session():
    from conftest import settle_session

    cl = clinician(app)

    # End an active therapy session from Model Monitoring.
    therapy_patient = journey_patient(app, "End Therapy Tessa")
    started_therapy = therapy_patient.post("/api/therapy/sessions", headers=H).json()
    sid = started_therapy["session_id"]
    settle_session(therapy_patient, sid, states=("awaiting_reply",))
    assert cl.post(
        f"/api/review/monitoring/sessions/therapy/{sid}/intervene",
        json={"message": "Checking in before closing."},
        headers=H,
    ).status_code == 200

    ended_therapy = cl.post(f"/api/review/monitoring/sessions/therapy/{sid}/end", headers=H)
    assert ended_therapy.status_code == 200
    assert ended_therapy.json()["state"] == "complete"
    assert ended_therapy.json()["is_live"] is False
    assert ended_therapy.json()["clinician_intervening"] is False

    patient_therapy = therapy_patient.get(f"/api/therapy/sessions/{sid}").json()
    assert patient_therapy["state"] == "complete"
    assert "ended by your clinician" in (patient_therapy["summary"].get("note") or "")
    assert cl.post(f"/api/review/monitoring/sessions/therapy/{sid}/end", headers=H).status_code == 409

    # End an active assessment session from Model Monitoring.
    assess_patient = new_patient(app, "End Assess Alex")
    started_assess = assess_patient.post("/api/assessments", headers=H).json()
    aid = started_assess["assessment_id"]
    assert cl.post(
        f"/api/review/monitoring/sessions/assessment/{aid}/intervene",
        json={"message": "Ending intake early for direct follow-up."},
        headers=H,
    ).status_code == 200

    ended_assess = cl.post(f"/api/review/monitoring/sessions/assessment/{aid}/end", headers=H)
    assert ended_assess.status_code == 200
    assert ended_assess.json()["state"] == "complete"
    assert ended_assess.json()["is_live"] is False
    assert ended_assess.json()["clinician_intervening"] is False

    assess_row = db.one("SELECT state, end_reason, clinician_intervening FROM assessments WHERE id=?", aid)
    assert assess_row["state"] == "complete"
    assert assess_row["end_reason"] == "clinician_ended"
    assert assess_row["clinician_intervening"] == 0
    assert cl.post(f"/api/review/monitoring/sessions/assessment/{aid}/end", headers=H).status_code == 409
