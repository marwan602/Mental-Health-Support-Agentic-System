"""Clinician side: queue, patients, case overview, assessment review, plan decision, session detail."""
from datetime import datetime, timezone

from . import db, plan_service
from .assessment_service import CATEGORY
from .ports import EngineError

END_TEXT = {"completed": "Interview complete", "participant_stop": "Stopped by patient", "question_limit": "Question limit reached",
            "no_more_topics": "No more topics", "no_direction": "Ended early", "engine_limit": "Ended by the system"}

VALID_OUTCOMES = ("agree", "amend", "insufficient_evidence", "provisional_confirmed", "out_of_scope", "no_disorder")

_RECENT_ACTIONS = {
    "review.outcome": "Assessment reviewed",
    "review.request_info": "Clarification requested",
    "plan.approved": "Treatment plan approved",
    "plan.returned": "Treatment plan returned",
    "progress.approve": "Progress approved",
    "progress.escalate": "Progress escalated",
    "progress.continue": "Progress reviewed (continue plan)",
    "progress.adjust": "Progress reviewed (adjust plan)",
    "progress.followup": "Progress reviewed (follow-up)",
    "safety.handled": "Safety alert handled",
}


def _resolve_audit_patient_name(action: str, target: str | None) -> str | None:
    if not target:
        return None
    row = None
    if action.startswith("review."):
        row = db.one("SELECT u.name FROM assessments a JOIN users u ON u.id=a.patient_id WHERE a.id=?", target)
    elif action.startswith("plan."):
        row = db.one("SELECT u.name FROM plans p JOIN users u ON u.id=p.patient_id WHERE p.id=?", target)
    elif action.startswith("progress."):
        row = db.one("SELECT name FROM users WHERE id=?", target)
    elif action == "safety.handled":
        row = db.one("SELECT u.name FROM safety_flags f JOIN users u ON u.id=f.patient_id WHERE f.id=?", target)
    return row["name"] if row else None


def _recent_activity(clinician_id: str) -> list[dict]:
    placeholders = ",".join("?" for _ in _RECENT_ACTIONS)
    rows = db.q(
        f"SELECT action, target, at FROM audit WHERE actor_id=? AND action IN ({placeholders}) ORDER BY at DESC LIMIT 10",
        clinician_id,
        *_RECENT_ACTIONS.keys(),
    )
    out = []
    for r in rows:
        label = _RECENT_ACTIONS[r["action"]]
        name = _resolve_audit_patient_name(r["action"], r["target"])
        out.append({"text": f"{name} · {label}" if name else label, "at": r["at"]})
    return out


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
            flags.append({"id": f["id"], "patient_id": u["id"], "name": u["name"], "patient_name": u["name"],
                          "source": f["source"], "detail": f["detail"] or "", "at": f["created_at"]})
    recent = _recent_activity(clinician_id)
    return {"due": len(items), "done": done, "items": items, "recent": recent, "safety_flags": flags}


def patients(clinician_id: str, flt: str = "all", search: str = "") -> dict:
    out = []
    needle = (search or "").strip().lower()
    for u in _patients(clinician_id):
        if needle and needle not in (u["name"] or "").lower() and needle not in (u["email"] or "").lower():
            continue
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
        out.append({
            "id": u["id"],
            "patient_id": u["id"],
            "name": u["name"],
            "email": u["email"],
            "age": u["age"],
            "assessment_state": a["state"] if a else None,
            "plan_status": plan_service.api_status(p),
            "status_line": line,
            "kind": kind,
        })
    return {"patients": out}


def case(clinician_id: str, patient_id: str) -> dict:
    u = _check(clinician_id, patient_id)
    latest_a = db.one("SELECT * FROM assessments WHERE patient_id=? ORDER BY created_at DESC LIMIT 1", patient_id)
    a = db.one("SELECT * FROM assessments WHERE patient_id=? AND state='complete' ORDER BY created_at DESC LIMIT 1", patient_id)
    p = plan_service.latest(patient_id)
    sessions = db.q("SELECT * FROM therapy_sessions WHERE patient_id=? ORDER BY number", patient_id)
    session_list = [{"session_id": s["id"], "number": s["number"], "state": s["state"], "completed_at": s["completed_at"]} for s in sessions]
    status = "Pending assessment findings review" if a and not a["outcome"] else "Pending treatment plan review" if p and p["status"] == "ready" and p["decision"] == "pending" else "Up to date"
    return {
        "patient": {"id": u["id"], "name": u["name"], "email": u["email"], "age": u["age"]},
        "case_status": status,
        "assessment_state": latest_a["state"] if latest_a else None,
        "assessment": {"id": a["id"], "state": a["state"], "outcome": a["outcome"], "completed_at": a["completed_at"]} if a else None,
        "plan": {"id": p["id"], "status": plan_service.api_status(p), "decision": p["decision"]} if p else None,
        "sessions": session_list,
        "sections": [
            {"key": "assessment", "title": "Assessment & diagnostic handoff", "id": a["id"] if a else None,
             "status": ("Reviewed" if a["outcome"] else "Provisional · Review pending") if a else "Not started", "open": bool(a)},
            {"key": "plan", "title": "Treatment plan", "id": None,
             "status": ("Approved" if p["decision"] == "approved" else "Returned" if p["decision"] == "returned" else "Draft · Decision pending") if p and p["status"] == "ready" else "Not ready", "open": bool(p and p["status"] == "ready")},
            {"key": "sessions", "title": "Therapy sessions", "id": None,
             "status": f"{sum(1 for s in sessions if s['state'] == 'complete')} completed", "open": bool(sessions),
             "sessions": session_list,
             "items": [{"id": s["id"], "session_id": s["id"], "number": s["number"], "state": s["state"]} for s in sessions]},
        ],
    }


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
    return {
        "id": a["id"],
        "patient": {"id": u["id"], "name": u["name"], "email": u["email"], "age": u["age"]},
        "category": CATEGORY.get(label or "", "Not enough to go on yet"),
        "ended_because": END_TEXT.get(a["end_reason"] or "", a["end_reason"] or ""),
        "provisional": True,
        "label_display": asm.get("primary_label_display"),
        "label": label,
        "supporting_finding_ids": asm.get("supporting_finding_ids", []),
        "alternatives": [{"label": x["label"], "reason": x["reason"], "finding_ids": x["finding_ids"]} for x in asm.get("alternatives", [])],
        "limits": asm.get("interpretation_limits", []),
        "evidence": [{"finding_id": e["finding_id"], "topic": e["topic"], "status": e["status"], "quote": e["quote"], "message_id": e["message_id"]}
                     for e in h.get("evidence", [])],
        "planning_context": [{"field": k, "status": v["status"], "statements": [s["text"] for s in v["statements"]]}
                             for k, v in h.get("planning_context", {}).items()],
        "open_questions": [{"question": q["question"], "why_it_matters": q["why_it_matters"]} for q in h.get("open_questions", [])],
        "next_step_preference": (h.get("next_step_preference") or {}).get("status"),
        "transcript": transcript,
        "messages": transcript,
        "closing_text": a["closing_text"],
        "handoff": h,
        "clinician_interpretation": a["interpretation"],
        "info_request": a["info_request"],
        "outcome": {"state": a["outcome"], "interpretation": a["interpretation"], "info_request": a["info_request"]},
        "handoff_schema_version": h.get("schema_version"),
    }


def set_outcome(clinician_id: str, aid: str, outcome: str, interpretation: str) -> dict:
    a = db.one("SELECT * FROM assessments WHERE id=?", aid)
    if not a:
        raise EngineError("SESSION_NOT_FOUND", "Assessment not found.")
    _check(clinician_id, a["patient_id"])
    if outcome not in VALID_OUTCOMES:
        raise EngineError("INVALID_INPUT", "Choose a valid clinical outcome.")
    cleaned = (interpretation or "").strip()
    db.run("UPDATE assessments SET outcome=?, interpretation=?, reviewed_at=? WHERE id=?", outcome, cleaned, db.now(), aid)
    db.audit(clinician_id, "review.outcome", aid)
    return {"outcome": outcome, "interpretation": cleaned}


def request_info(clinician_id: str, aid: str, note: str) -> dict:
    a = db.one("SELECT * FROM assessments WHERE id=?", aid)
    if not a:
        raise EngineError("SESSION_NOT_FOUND", "Assessment not found.")
    _check(clinician_id, a["patient_id"])
    cleaned = (note or "").strip()
    if not cleaned:
        raise EngineError("INVALID_INPUT", "Enter a follow-up note or question to send.")
    db.run("UPDATE assessments SET info_request=? WHERE id=?", cleaned, aid)
    db.audit(clinician_id, "review.request_info", aid)
    return {"ok": True, "info_request": cleaned}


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
    fb = db.one("SELECT rating, note, created_at FROM session_feedback WHERE session_id=?", sid)
    return {"patient": {"id": u["id"], "name": u["name"]}, "number": s["number"], "state": s["state"], "goal": summary.get("focus") or agenda.get("goal", ""),
            "agenda": agenda.get("objectives", []), "delivered": summary.get("delivered", []),
            "updates": {"thoughts": [t["text"] for t in patch.get("therapy_updates", []) if t.get("category") == "automatic_thoughts"],
                        "homework": [h["task"] for h in patch.get("homework_updates", [])], "coping": patch.get("new_coping_strategies", []),
                        "risk_note": patch.get("risk_history_note")},
            "next_topics": summary.get("next_topics", []), "note": summary.get("note"),
            "transcript": [{"speaker": m["speaker"], "text": m["text"]} for m in msgs], "turns": sum(1 for m in msgs if m["speaker"] == "patient"),
            "feedback": {"rating": fb["rating"], "note": fb["note"], "at": fb["created_at"]} if fb else None,
            "state_patch_status": archive.get("state_patch_status")}
