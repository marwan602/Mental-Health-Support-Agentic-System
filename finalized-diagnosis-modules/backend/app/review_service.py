"""Clinician side: queue, patients, case overview, assessment review, plan decision, session detail."""
from datetime import datetime, timezone

from . import db, plan_service
from .assessment_service import CATEGORY
from .ports import EngineError

END_TEXT = {"completed": "Interview complete", "participant_stop": "Stopped by patient", "question_limit": "Question limit reached",
            "no_more_topics": "No more topics", "no_direction": "Ended early", "engine_limit": "Ended by the system"}


def _patients(clinician_id: str):
    return db.q("""SELECT u.* FROM users u JOIN assignments a ON a.patient_id=u.id WHERE a.clinician_id=? ORDER BY u.name""", clinician_id)


def _check(clinician_id: str, patient_id: str):
    row = db.one("SELECT u.* FROM users u JOIN assignments a ON a.patient_id=u.id WHERE a.clinician_id=? AND u.id=?", clinician_id, patient_id)
    if not row:
        raise EngineError("SESSION_NOT_FOUND", "Patient not found.")
    return row


def _due(created: str) -> str:
    d = datetime.fromisoformat(created)
    return "today" if d.date() == datetime.now(timezone.utc).date() else d.strftime("%a")


def queue(clinician_id: str) -> dict:
    items, done = [], 0
    for u in _patients(clinician_id):
        a = db.one("SELECT * FROM assessments WHERE patient_id=? AND state='complete' ORDER BY created_at DESC LIMIT 1", u["id"])
        if a:
            if a["outcome"]:
                done += 1
            else:
                items.append({"patient_id": u["id"], "name": u["name"], "kind": "assessment", "label": "Assessment findings",
                              "due": _due(a["completed_at"] or a["created_at"]), "status": "pending", "assessment_id": a["id"]})
        p = plan_service.latest(u["id"])
        if p and p["status"] == "ready":
            if p["decision"] == "pending":
                rat = (p["rationale"] or "").strip()
                label = f"Plan review requested — {rat}" if rat.startswith("Session ") else "Treatment plan"
                items.append({"patient_id": u["id"], "name": u["name"], "kind": "plan", "label": label,
                              "due": _due(p["ready_at"] or p["created_at"]), "status": "pending"})
            else:
                done += 1
    flags = []
    for u in _patients(clinician_id):
        for f in db.q("SELECT * FROM safety_flags WHERE patient_id=? AND handled_at IS NULL ORDER BY created_at DESC", u["id"]):
            flags.append({"id": f["id"], "patient_id": u["id"], "name": u["name"], "source": f["source"], "at": f["created_at"]})
    recent = [{"text": f"{r['name']} · {r['kind']} reviewed", "at": r["at"]} for r in db.q(
        """SELECT u.name AS name, CASE WHEN au.action LIKE 'plan.%' THEN 'Treatment plan' ELSE 'Assessment' END AS kind, au.at AS at
           FROM audit au JOIN users u ON u.id=au.actor_id WHERE au.action IN ('review.outcome') LIMIT 0""")]
    return {"due": len(items), "done": done, "items": items, "recent": recent, "safety_flags": flags}


def patients(clinician_id: str, flt: str = "all") -> dict:
    out = []
    for u in _patients(clinician_id):
        a = db.one("SELECT * FROM assessments WHERE patient_id=? ORDER BY created_at DESC LIMIT 1", u["id"])
        p = plan_service.latest(u["id"])
        kind, line = "assessment", "No assessment yet"
        if a and a["state"] != "complete":
            line = "Assessment in progress"
        elif a and not a["outcome"]:
            line = "Pending assessment findings review"
        elif p and p["status"] == "ready" and p["decision"] == "pending":
            kind, line = "plan", "Pending treatment plan review"
        elif p and p["decision"] == "approved":
            kind, line = "plan", "Plan approved"
        elif p and p["decision"] == "returned":
            kind, line = "plan", "Plan returned for revision"
        elif a:
            line = "Assessment reviewed"
        if flt in ("assessment", "plan") and kind != flt:
            continue
        out.append({"patient_id": u["id"], "name": u["name"], "status_line": line, "kind": kind})
    return {"patients": out}


def case(clinician_id: str, patient_id: str) -> dict:
    u = _check(clinician_id, patient_id)
    a = db.one("SELECT * FROM assessments WHERE patient_id=? AND state='complete' ORDER BY created_at DESC LIMIT 1", patient_id)
    p = plan_service.latest(patient_id)
    sessions = db.q("SELECT * FROM therapy_sessions WHERE patient_id=? ORDER BY number", patient_id)
    status = "Pending assessment findings review" if a and not a["outcome"] else "Pending treatment plan review" if p and p["status"] == "ready" and p["decision"] == "pending" else "Up to date"
    return {"patient": {"id": u["id"], "name": u["name"], "age": u["age"]}, "case_status": status, "sections": [
        {"key": "assessment", "title": "Assessment & diagnostic handoff", "id": a["id"] if a else None,
         "status": ("Reviewed" if a["outcome"] else "Provisional · Review pending") if a else "Not started", "open": bool(a)},
        {"key": "plan", "title": "Treatment plan", "id": None,
         "status": ("Approved" if p["decision"] == "approved" else "Returned" if p["decision"] == "returned" else "Draft · Decision pending") if p and p["status"] == "ready" else "Not ready", "open": bool(p and p["status"] == "ready")},
        {"key": "sessions", "title": "Therapy sessions", "id": None,
         "status": f"{sum(1 for s in sessions if s['state'] == 'complete')} completed", "open": bool(sessions),
         "sessions": [{"session_id": s["id"], "number": s["number"], "state": s["state"], "completed_at": s["completed_at"]} for s in sessions],
         "items": [{"id": s["id"], "session_id": s["id"], "number": s["number"], "state": s["state"]} for s in sessions]}]}


def assessment(clinician_id: str, aid: str) -> dict:
    a = db.one("SELECT * FROM assessments WHERE id=?", aid)
    if not a:
        raise EngineError("SESSION_NOT_FOUND", "Assessment not found.")
    u = _check(clinician_id, a["patient_id"])
    h = db.jload(a["handoff_json"], {})
    asm = h.get("assessment", {})
    msgs = db.q("SELECT * FROM assessment_messages WHERE assessment_id=? ORDER BY seq", aid)
    transcript = [{"message_id": f"m{i + 1:04d}", "speaker": m["speaker"], "text": m["text"]} for i, m in enumerate(msgs)]
    label = asm.get("primary_label")
    return {"patient": {"id": u["id"], "name": u["name"], "age": u["age"]}, "category": CATEGORY.get(label or "", "Not enough to go on yet"),
            "ended_because": END_TEXT.get(a["end_reason"] or "", a["end_reason"] or ""), "provisional": True,
            "label_display": asm.get("primary_label_display"), "label": label, "supporting_finding_ids": asm.get("supporting_finding_ids", []),
            "alternatives": [{"label": x["label"], "reason": x["reason"], "finding_ids": x["finding_ids"]} for x in asm.get("alternatives", [])],
            "limits": asm.get("interpretation_limits", []),
            "evidence": [{"finding_id": e["finding_id"], "topic": e["topic"], "status": e["status"], "quote": e["quote"], "message_id": e["message_id"]}
                         for e in h.get("evidence", [])],
            "planning_context": [{"field": k, "status": v["status"], "statements": [s["text"] for s in v["statements"]]}
                                 for k, v in h.get("planning_context", {}).items()],
            "open_questions": [{"question": q["question"], "why_it_matters": q["why_it_matters"]} for q in h.get("open_questions", [])],
            "next_step_preference": (h.get("next_step_preference") or {}).get("status"), "transcript": transcript,
            "outcome": {"state": a["outcome"], "interpretation": a["interpretation"], "info_request": a["info_request"]},
            "handoff_schema_version": h.get("schema_version")}


def set_outcome(clinician_id: str, aid: str, outcome: str, interpretation: str) -> dict:
    a = db.one("SELECT * FROM assessments WHERE id=?", aid)
    if not a:
        raise EngineError("SESSION_NOT_FOUND", "Assessment not found.")
    _check(clinician_id, a["patient_id"])
    if outcome not in ("agree", "amend", "insufficient_evidence"):
        raise EngineError("INVALID_INPUT", "Choose agree, amend or insufficient evidence.")
    db.run("UPDATE assessments SET outcome=?, interpretation=?, reviewed_at=? WHERE id=?", outcome, (interpretation or "").strip(), db.now(), aid)
    db.audit(clinician_id, "review.outcome", aid)
    return {"outcome": outcome}


def request_info(clinician_id: str, aid: str, note: str) -> dict:
    a = db.one("SELECT * FROM assessments WHERE id=?", aid)
    if not a:
        raise EngineError("SESSION_NOT_FOUND", "Assessment not found.")
    _check(clinician_id, a["patient_id"])
    db.run("UPDATE assessments SET info_request=? WHERE id=?", (note or "").strip(), aid)
    db.audit(clinician_id, "review.request_info", aid)
    return {"ok": True}


def plan(clinician_id: str, patient_id: str) -> dict:
    _check(clinician_id, patient_id)
    return plan_service.clinician_view(patient_id)


def plan_decision(clinician_id: str, patient_id: str, decision: str, rationale: str) -> dict:
    _check(clinician_id, patient_id)
    return plan_service.decide(clinician_id, patient_id, decision, rationale)


def session(clinician_id: str, sid: str) -> dict:
    s = db.one("SELECT * FROM therapy_sessions WHERE id=?", sid)
    if not s:
        raise EngineError("SESSION_NOT_FOUND", "Session not found.")
    u = _check(clinician_id, s["patient_id"])
    archive = db.jload(s["archive_json"], {})
    patch = archive.get("state_patch", {})
    summary = db.jload(s["summary_json"], {})
    agenda = db.jload(s["agenda_json"], {})
    msgs = db.q("SELECT * FROM therapy_messages WHERE session_id=? ORDER BY seq", sid)
    return {"patient": {"id": u["id"], "name": u["name"]}, "number": s["number"], "state": s["state"], "goal": summary.get("focus") or agenda.get("goal", ""),
            "agenda": agenda.get("objectives", []), "delivered": summary.get("delivered", []),
            "updates": {"thoughts": [t["text"] for t in patch.get("therapy_updates", []) if t.get("category") == "automatic_thoughts"],
                        "homework": [h["task"] for h in patch.get("homework_updates", [])], "coping": patch.get("new_coping_strategies", []),
                        "risk_note": patch.get("risk_history_note")},
            "next_topics": summary.get("next_topics", []), "note": summary.get("note"),
            "transcript": [{"speaker": m["speaker"], "text": m["text"]} for m in msgs], "turns": sum(1 for m in msgs if m["speaker"] == "patient"),
            "state_patch_status": archive.get("state_patch_status")}
