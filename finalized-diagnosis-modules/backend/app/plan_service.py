"""Module 2 flow: plan generation (background), patient and clinician views, clinician decision."""
from . import config, core, db, plan_text
from .ports import EngineError


def create(patient_id: str, assessment_id: str) -> str:
    existing = db.one("SELECT id, status FROM plans WHERE assessment_id=?", assessment_id)
    if existing:
        if existing["status"] == "failed":
            db.run("UPDATE plans SET status='generating', error=NULL WHERE id=?", existing["id"])
            core.enqueue("plan_generate", existing["id"])
        return existing["id"]
    pid = db.new_id()
    db.run("INSERT INTO plans(id, patient_id, assessment_id, status, mode, created_at) VALUES(?,?,?,?,?,?)",
           pid, patient_id, assessment_id, "generating", config.TREATMENT_MODE, db.now())
    db.audit(patient_id, "plan.requested", pid)
    core.enqueue("plan_generate", pid)
    return pid


def _fail_plan(plan_id: str, why: str) -> None:
    db.run("UPDATE plans SET status='failed', error=? WHERE id=?", why, plan_id)


@core.handler("plan_generate", on_failure=_fail_plan)
def run(plan_id: str) -> None:
    p = db.one("SELECT * FROM plans WHERE id=?", plan_id)
    if not p or p["status"] == "ready":
        return
    record = core.patient_record(p["patient_id"])
    try:
        ad = core.adapter("treatment")
        result = core.with_reconnect(lambda: ad.generate(record), lambda on: None)
    except EngineError as err:
        db.run("UPDATE plans SET status='failed', error=? WHERE id=?", f"{err.code}: {err.message}", plan_id)
        return
    if not plan_text.has_plan_content(plan_text.parse(result.raw_text)):       # the generator sometimes drifts from its template: try once more
        try:
            result = ad.generate(record)
        except EngineError as err:
            db.run("UPDATE plans SET status='failed', error=? WHERE id=?", f"{err.code}: {err.message}", plan_id)
            return
        if not plan_text.has_plan_content(plan_text.parse(result.raw_text)):
            db.run("UPDATE plans SET status='failed', error=? WHERE id=?", "The plan had no weekly timeline or next-steps plan.", plan_id)
            return
    db.run("UPDATE plans SET status='ready', raw_text=?, mode=?, ready_at=?, error=NULL WHERE id=?",
           result.raw_text, result.mode, db.now(), plan_id)
    db.audit(p["patient_id"], "plan.ready", plan_id)


def latest(patient_id: str):
    return db.one("SELECT * FROM plans WHERE patient_id=? ORDER BY created_at DESC LIMIT 1", patient_id)


def api_status(p) -> str:
    if p is None:
        return "none"
    if p["status"] in ("generating", "failed"):
        return p["status"]
    return {"pending": "ready", "approved": "approved", "returned": "returned"}[p["decision"]]


def patient_view(patient_id: str) -> dict:
    p = latest(patient_id)
    a = db.one("SELECT * FROM assessments WHERE patient_id=? AND state='complete' ORDER BY created_at DESC LIMIT 1", patient_id)
    reasons = core.clinical_gate(db.jload(a["handoff_json"], {})) if a else []
    out = {"status": api_status(p), "gate": {"allowed": bool(a) and not reasons, "reasons": reasons},
           "plan": None, "decision": {"state": p["decision"] if p else "pending", "rationale": None}}
    if p and p["status"] == "ready":
        from . import therapy_service
        out["plan"] = plan_text.patient_view(plan_text.parse(p["raw_text"]))
        out["total_sessions"] = therapy_service.total_sessions(patient_id)
        out["completed_sessions"] = therapy_service._completed(patient_id)
        out["decision"]["rationale"] = p["rationale"] if p["decision"] == "returned" else None
    return out


def generate_requested(patient_id: str) -> dict:
    a = db.one("SELECT * FROM assessments WHERE patient_id=? AND state='complete' ORDER BY created_at DESC LIMIT 1", patient_id)
    if not a:
        raise EngineError("GATE_BLOCKED", "Finish the assessment first.")
    reasons = core.clinical_gate(db.jload(a["handoff_json"], {}))
    if reasons:
        raise EngineError("GATE_BLOCKED", " ".join(reasons))
    p = latest(patient_id)
    if p and p["status"] in ("ready", "generating"):
        raise EngineError("PLAN_EXISTS", "A plan already exists.")
    create(patient_id, a["id"])
    return {"status": "generating"}


def clinician_view(patient_id: str) -> dict:
    p = latest(patient_id)
    if not p or p["status"] != "ready":
        return {"status": api_status(p), "plan": None, "raw_text": None, "summary": None, "rationale": None,
                "decision": {"state": "pending", "rationale": None}}
    parsed = plan_text.parse(p["raw_text"])
    return {"status": api_status(p), "plan": {**parsed, "diagnosis": parsed["header"].get("diagnosis")}, "raw_text": p["raw_text"],
            "summary": parsed.get("goal") or None, "rationale": p["rationale"],
            "decision": {"state": p["decision"], "rationale": p["rationale"]}, "mode": p["mode"]}


def decide(clinician_id: str, patient_id: str, decision: str, rationale: str) -> dict:
    p = latest(patient_id)
    if not p or p["status"] != "ready":
        raise EngineError("PLAN_NOT_READY", "There is no plan to review yet.")
    decision_map = {"approve": "approved", "approved": "approved", "return": "returned", "returned": "returned"}
    state = decision_map.get(decision)
    if not state:
        raise EngineError("INVALID_INPUT", "Choose approve or return.")
    cleaned = (rationale or "").strip()
    if not cleaned:
        raise EngineError("INVALID_INPUT", "Add your rationale before deciding.")
    db.run("UPDATE plans SET decision=?, rationale=?, decided_by=?, decided_at=? WHERE id=?", state, cleaned, clinician_id, db.now(), p["id"])
    db.audit(clinician_id, f"plan.{state}", p["id"])
    return {"decision": state, "rationale": cleaned}
