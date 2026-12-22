"""Clinician side: queue, patients, case overview, assessment review, plan decision, session detail."""
from datetime import datetime, timezone

from . import config, db, plan_service
from .assessment_service import CATEGORY
from .ports import EngineError

END_TEXT = {"completed": "Interview complete", "participant_stop": "Stopped by patient", "question_limit": "Question limit reached",
            "no_more_topics": "No more topics", "no_direction": "Ended early", "engine_limit": "Ended by the system",
            "clinician_ended": "Ended by clinician"}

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
    "monitoring.intervene": "Intervened in live session",
    "monitoring.release": "Handed session back to AI",
    "monitoring.end_session": "Ended session",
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
    elif action.startswith("monitoring."):
        row = (
            db.one("SELECT u.name FROM assessments a JOIN users u ON u.id=a.patient_id WHERE a.id=?", target)
            or db.one("SELECT u.name FROM therapy_sessions s JOIN users u ON u.id=s.patient_id WHERE s.id=?", target)
        )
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


# ------------------------------------------------------------------ model monitoring & intervention ---

def _user_name(user_id: str | None) -> str | None:
    if not user_id:
        return None
    row = db.one("SELECT name FROM users WHERE id=?", user_id)
    return row["name"] if row else None


def _load_monitoring_target(clinician_id: str, kind: str, session_id: str):
    if kind == "assessment":
        record = db.one("SELECT * FROM assessments WHERE id=?", session_id)
        if not record:
            raise EngineError("SESSION_NOT_FOUND", "Assessment not found.")
    elif kind == "therapy":
        record = db.one("SELECT * FROM therapy_sessions WHERE id=?", session_id)
        if not record:
            raise EngineError("SESSION_NOT_FOUND", "Therapy session not found.")
    else:
        raise EngineError("INVALID_INPUT", "Invalid session type.")
    patient = _check(clinician_id, record["patient_id"])
    return record, patient


def _open_flags_for_patient(patient_id: str) -> list[dict]:
    rows = db.q(
        "SELECT id, source, detail, created_at FROM safety_flags WHERE patient_id=? AND handled_at IS NULL ORDER BY created_at DESC",
        patient_id,
    )
    return [{"id": row["id"], "source": row["source"], "detail": row["detail"] or "", "at": row["created_at"]} for row in rows]


def _severity_rank(severity: str) -> int:
    return {"severe": 2, "moderate": 1, "normal": 0}.get(severity, 0)


def _load_assessment_fallback_decisions(engine_mode: str, engine_ref: str) -> list[dict]:
    import json
    try:
        decisions_path = config.ENGINE_STORAGE / f"assessment-{engine_mode}" / engine_ref / "planner_decisions.json"
        if decisions_path.is_file():
            return json.loads(decisions_path.read_text(encoding="utf8")) or []
    except (OSError, ValueError):
        pass
    return []


def monitoring_overview(clinician_id: str) -> dict:
    patients_out = []
    total_live = 0
    total_severe = 0
    total_interventions = 0

    for patient in _patients(clinician_id):
        patient_id = patient["id"]
        open_flags = _open_flags_for_patient(patient_id)
        latest_checkin = db.one("SELECT total, created_at FROM checkins WHERE patient_id=? ORDER BY created_at DESC LIMIT 1", patient_id)
        latest_core_score = latest_checkin["total"] if latest_checkin else None

        sessions_out = []
        assessments = db.q("SELECT * FROM assessments WHERE patient_id=? ORDER BY created_at ASC", patient_id)
        multiple_assessments = len(assessments) > 1
        for index, assessment_row in enumerate(assessments, 1):
            msg_stats = db.one(
                "SELECT COUNT(*) AS cnt, MAX(created_at) AS last_at FROM assessment_messages WHERE assessment_id=?",
                assessment_row["id"],
            )
            has_safety_flag = any(flag["source"] == "assessment" for flag in open_flags)
            is_live = assessment_row["state"] != "complete"
            is_intervening = bool(assessment_row["clinician_intervening"])
            if has_safety_flag:
                severity = "severe"
            elif assessment_row["state"] == "failed":
                severity = "moderate"
            else:
                severity = "normal"
            if is_live:
                total_live += 1
            if is_intervening:
                total_interventions += 1
            sessions_out.append({
                "kind": "assessment",
                "id": assessment_row["id"],
                "label": f"Assessment #{index}" if multiple_assessments else "Assessment",
                "number": index,
                "state": assessment_row["state"],
                "mode": assessment_row["engine_mode"],
                "is_live": is_live,
                "clinician_intervening": is_intervening,
                "intervening_clinician_name": _user_name(assessment_row["intervening_clinician_id"]),
                "phase": None,
                "focus": "Initial clinical assessment",
                "safety_triggered": has_safety_flag,
                "severity": severity,
                "message_count": msg_stats["cnt"] if msg_stats else 0,
                "created_at": assessment_row["created_at"],
                "updated_at": (msg_stats["last_at"] if msg_stats and msg_stats["last_at"] else assessment_row["created_at"]),
                "completed_at": assessment_row["completed_at"],
            })

        therapy_rows = db.q("SELECT * FROM therapy_sessions WHERE patient_id=? ORDER BY number ASC, created_at ASC", patient_id)
        for therapy_row in therapy_rows:
            summary = db.jload(therapy_row["summary_json"], {}) or {}
            if summary.get("empty"):
                continue
            agenda = db.jload(therapy_row["agenda_json"], {}) or {}
            msg_rows = db.q("SELECT meta_json, created_at FROM therapy_messages WHERE session_id=?", therapy_row["id"])
            msg_safety = any((db.jload(mr["meta_json"], {}) or {}).get("safety") for mr in msg_rows)
            flag_match = any(
                flag["source"] == "therapy" and (not flag["detail"] or f"session {therapy_row['number']}" in flag["detail"].lower())
                for flag in open_flags
            )
            safety_triggered = msg_safety or flag_match
            is_live = therapy_row["state"] != "complete"
            is_intervening = bool(therapy_row["clinician_intervening"])
            if safety_triggered:
                severity = "severe"
            elif therapy_row["state"] == "failed":
                severity = "moderate"
            else:
                severity = "normal"
            if is_live:
                total_live += 1
            if is_intervening:
                total_interventions += 1
            last_at = max((mr["created_at"] for mr in msg_rows if mr["created_at"]), default=therapy_row["created_at"])
            sessions_out.append({
                "kind": "therapy",
                "id": therapy_row["id"],
                "label": f"Therapy Session {therapy_row['number']}",
                "number": therapy_row["number"],
                "state": therapy_row["state"],
                "mode": therapy_row["mode"],
                "is_live": is_live,
                "clinician_intervening": is_intervening,
                "intervening_clinician_name": _user_name(therapy_row["intervening_clinician_id"]),
                "phase": therapy_row["phase"] or "check_in",
                "focus": agenda.get("goal") or summary.get("focus") or "",
                "safety_triggered": safety_triggered,
                "severity": severity,
                "message_count": len(msg_rows),
                "created_at": therapy_row["created_at"],
                "updated_at": last_at,
                "completed_at": therapy_row["completed_at"],
            })

        patient_severity = "normal"
        if open_flags or (latest_core_score is not None and latest_core_score >= 25) or any(s["severity"] == "severe" for s in sessions_out):
            patient_severity = "severe"
        elif (latest_core_score is not None and latest_core_score >= 15) or any(s["severity"] == "moderate" for s in sessions_out):
            patient_severity = "moderate"

        if patient_severity == "severe":
            total_severe += 1

        patients_out.append({
            "id": patient_id,
            "name": patient["name"],
            "email": patient["email"],
            "age": patient["age"],
            "severity": patient_severity,
            "latest_core_score": latest_core_score,
            "open_safety_flags": open_flags,
            "has_active_session": any(s["is_live"] for s in sessions_out),
            "has_clinician_intervention": any(s["clinician_intervening"] for s in sessions_out),
            "sessions": sessions_out,
        })

    patients_out.sort(key=lambda item: (
        0 if item["has_clinician_intervention"] else 1,
        -_severity_rank(item["severity"]),
        0 if item["has_active_session"] else 1,
        (item["name"] or "").lower(),
    ))

    return {
        "patients": patients_out,
        "summary": {
            "total_patients": len(patients_out),
            "live_sessions": total_live,
            "severe_alerts": total_severe,
            "active_interventions": total_interventions,
        },
    }


def monitoring_session(clinician_id: str, kind: str, session_id: str) -> dict:
    record, patient = _load_monitoring_target(clinician_id, kind, session_id)
    open_flags = _open_flags_for_patient(patient["id"])
    intervening_name = _user_name(record["intervening_clinician_id"])

    if kind == "assessment":
        rows = db.q("SELECT * FROM assessment_messages WHERE assessment_id=? ORDER BY seq", session_id)
        fallback_decisions = []
        if any(r["speaker"] == "interviewer" and not r["reasoning_json"] for r in rows):
            fallback_decisions = _load_assessment_fallback_decisions(record["engine_mode"], record["engine_ref"])
        follow_up_index = 0
        messages = []
        for row in rows:
            stored = db.jload(row["reasoning_json"], None)
            reasoning = None
            clinician_name = None
            if row["speaker"] == "clinician":
                clinician_name = (stored or {}).get("clinician_name") or intervening_name
            elif row["speaker"] == "interviewer":
                if stored:
                    reasoning = stored
                elif row["kind"] == "opening":
                    reasoning = {
                        "stage": "opening",
                        "mode": record["engine_mode"],
                        "action": "ask",
                        "topic": "main_concern",
                        "information_goal": "Hear the patient's primary concern in their own words.",
                        "reason": "Opening the clinical assessment conversation.",
                    }
                elif row["kind"] in ("question", "follow_up") and follow_up_index < len(fallback_decisions):
                    dec = fallback_decisions[follow_up_index]
                    follow_up_index += 1
                    reasoning = {
                        "stage": "follow_up",
                        "mode": record["engine_mode"],
                        "action": dec.get("action") or "ask",
                        "topic": dec.get("topic"),
                        "information_goal": dec.get("information_goal"),
                        "reason": dec.get("reason") or "",
                        "evidence_ids": dec.get("evidence_ids") or [],
                        "listening_quote": dec.get("listening_quote"),
                        "delivery": dec.get("delivery"),
                    }
                elif row["kind"] == "closing" and fallback_decisions:
                    last_dec = fallback_decisions[-1]
                    reasoning = {
                        "stage": "closing",
                        "mode": record["engine_mode"],
                        "action": last_dec.get("action") or "finish",
                        "reason": last_dec.get("reason") or "Assessment concluded.",
                    }
            messages.append({
                "id": row["id"],
                "seq": row["seq"],
                "speaker": row["speaker"],
                "kind": row["kind"],
                "clinician_name": clinician_name,
                "text": row["text"],
                "created_at": row["created_at"],
                "safety": False,
                "reasoning": reasoning,
            })
        safety_triggered = any(flag["source"] == "assessment" for flag in open_flags)
        severity = "severe" if safety_triggered else ("moderate" if record["state"] == "failed" else "normal")
        return {
            "kind": "assessment",
            "id": record["id"],
            "label": "Assessment",
            "state": record["state"],
            "mode": record["engine_mode"],
            "is_live": record["state"] != "complete",
            "focus": "Initial clinical assessment",
            "phase": None,
            "patient": {"id": patient["id"], "name": patient["name"], "email": patient["email"], "age": patient["age"]},
            "open_safety_flags": open_flags,
            "severity": severity,
            "safety_triggered": safety_triggered,
            "clinician_intervening": bool(record["clinician_intervening"]),
            "intervening_clinician_id": record["intervening_clinician_id"],
            "intervening_clinician_name": intervening_name,
            "intervened_at": record["intervened_at"],
            "messages": messages,
            "created_at": record["created_at"],
            "completed_at": record["completed_at"],
        }

    # kind == "therapy"
    rows = db.q("SELECT * FROM therapy_messages WHERE session_id=? ORDER BY seq", session_id)
    agenda = db.jload(record["agenda_json"], {}) or {}
    summary = db.jload(record["summary_json"], {}) or {}
    messages = []
    any_msg_safety = False
    for row in rows:
        meta = db.jload(row["meta_json"], {}) or {}
        is_safety = bool(meta.get("safety"))
        if is_safety:
            any_msg_safety = True
        clinician_name = None
        reasoning = None
        if row["speaker"] == "clinician":
            clinician_name = meta.get("clinician_name") or intervening_name
        elif row["speaker"] == "therapist":
            if meta.get("reasoning"):
                reasoning = meta["reasoning"]
            else:
                reasoning = {
                    "stage": "session_start" if row["seq"] == 1 else "therapy_turn",
                    "mode": record["mode"],
                    "phase": meta.get("phase") or ("check_in" if row["seq"] == 1 else ""),
                    "session_control": meta.get("control") or "CONTINUE",
                    "intervention_id": meta.get("intervention") if meta.get("intervention") not in (None, "", "NONE") else None,
                    "safety_triggered": is_safety,
                    "next_action": "Turn recorded before detailed reasoning trace capture was enabled." if row["seq"] > 1 else "Session opening greeting.",
                }
        messages.append({
            "id": row["id"],
            "seq": row["seq"],
            "speaker": row["speaker"],
            "clinician_name": clinician_name,
            "text": row["text"],
            "created_at": row["created_at"],
            "safety": is_safety,
            "reasoning": reasoning,
        })
    flag_match = any(
        flag["source"] == "therapy" and (not flag["detail"] or f"session {record['number']}" in flag["detail"].lower())
        for flag in open_flags
    )
    safety_triggered = any_msg_safety or flag_match
    severity = "severe" if safety_triggered else ("moderate" if record["state"] == "failed" else "normal")
    return {
        "kind": "therapy",
        "id": record["id"],
        "label": f"Therapy Session {record['number']}",
        "number": record["number"],
        "state": record["state"],
        "mode": record["mode"],
        "is_live": record["state"] != "complete",
        "focus": agenda.get("goal") or summary.get("focus") or "",
        "phase": record["phase"] or "check_in",
        "patient": {"id": patient["id"], "name": patient["name"], "email": patient["email"], "age": patient["age"]},
        "open_safety_flags": open_flags,
        "severity": severity,
        "safety_triggered": safety_triggered,
        "clinician_intervening": bool(record["clinician_intervening"]),
        "intervening_clinician_id": record["intervening_clinician_id"],
        "intervening_clinician_name": intervening_name,
        "intervened_at": record["intervened_at"],
        "messages": messages,
        "created_at": record["created_at"],
        "completed_at": record["completed_at"],
    }


def _append_clinician_message(kind: str, session_id: str, clinician_id: str, clinician_name: str, text: str) -> None:
    if kind == "assessment":
        db.run(
            "INSERT INTO assessment_messages(assessment_id, seq, speaker, kind, text, question_id, engine_ref, reasoning_json, created_at) "
            "VALUES(?, (SELECT COALESCE(MAX(seq),0)+1 FROM assessment_messages WHERE assessment_id=?), ?, ?, ?, ?, ?, ?, ?)",
            session_id,
            session_id,
            "clinician",
            "clinician_chat",
            text,
            None,
            None,
            db.jdump({"clinician_id": clinician_id, "clinician_name": clinician_name}),
            db.now(),
        )
    else:
        db.run(
            "INSERT INTO therapy_messages(session_id, seq, speaker, text, turn_id, meta_json, created_at) "
            "VALUES(?, (SELECT COALESCE(MAX(seq),0)+1 FROM therapy_messages WHERE session_id=?), ?, ?, ?, ?, ?)",
            session_id,
            session_id,
            "clinician",
            text,
            None,
            db.jdump({"clinician_id": clinician_id, "clinician_name": clinician_name}),
            db.now(),
        )


def intervene_session(clinician_id: str, kind: str, session_id: str, initial_message: str = "") -> dict:
    record, _ = _load_monitoring_target(clinician_id, kind, session_id)
    if record["state"] == "complete":
        raise EngineError("SESSION_COMPLETE", "Cannot intervene in a completed session.")
    clinician_name = _user_name(clinician_id) or "Clinician"
    cleaned_message = (initial_message or "").strip()
    table = "assessments" if kind == "assessment" else "therapy_sessions"
    next_state = "awaiting_reply" if record["state"] in ("preparing", "processing", "paused", "failed") else record["state"]
    with db.tx():
        db.run(
            f"UPDATE {table} SET clinician_intervening=1, intervening_clinician_id=?, intervened_at=?, reconnecting=0, state=? WHERE id=?",
            clinician_id,
            db.now(),
            next_state,
            session_id,
        )
        if cleaned_message:
            _append_clinician_message(kind, session_id, clinician_id, clinician_name, cleaned_message)
    db.audit(clinician_id, "monitoring.intervene", session_id)
    return monitoring_session(clinician_id, kind, session_id)


def send_intervention_message(clinician_id: str, kind: str, session_id: str, text: str) -> dict:
    record, _ = _load_monitoring_target(clinician_id, kind, session_id)
    if record["state"] == "complete":
        raise EngineError("SESSION_COMPLETE", "This session is already complete.")
    if not record["clinician_intervening"]:
        raise EngineError("INTERVENTION_REQUIRED", "Take over the session before sending a message.")
    cleaned = (text or "").strip()
    if not cleaned:
        raise EngineError("INVALID_INPUT", "Write a message first.")
    clinician_name = _user_name(clinician_id) or "Clinician"
    with db.tx():
        _append_clinician_message(kind, session_id, clinician_id, clinician_name, cleaned)
    db.audit(clinician_id, "monitoring.message", session_id)
    return monitoring_session(clinician_id, kind, session_id)


def release_session(clinician_id: str, kind: str, session_id: str) -> dict:
    _load_monitoring_target(clinician_id, kind, session_id)
    table = "assessments" if kind == "assessment" else "therapy_sessions"
    with db.tx():
        db.run(
            f"UPDATE {table} SET clinician_intervening=0, intervening_clinician_id=NULL WHERE id=?",
            session_id,
        )
    db.audit(clinician_id, "monitoring.release", session_id)
    return monitoring_session(clinician_id, kind, session_id)


def end_monitored_session(clinician_id: str, kind: str, session_id: str) -> dict:
    import time
    from . import core

    record, patient = _load_monitoring_target(clinician_id, kind, session_id)
    if record["state"] == "complete":
        raise EngineError("SESSION_COMPLETE", "This session is already complete.")
    clinician_name = _user_name(clinician_id) or "Clinician"

    if kind == "assessment":
        config.engine_paths()
        from assessment_component.handoff import build_handoff, empty_notes

        closing = f"This assessment was ended by your clinician ({clinician_name})."
        source = {
            "protocol": "hawen-clinician-stop",
            "case_id": record["id"],
            "run_id": record["engine_ref"],
            "interview_finished_at": db.now(),
            "stop_reason": "patient_stop",
        }
        synthesis = {
            "provisional_label": "INSUFFICIENT_INFORMATION",
            "supporting_finding_ids": [],
            "alternatives": [],
            "missing_information": ["The assessment was ended early by a clinician."],
            "reviewed_gaps": [],
        }
        handoff = build_handoff(
            source,
            empty_notes(),
            [],
            [],
            synthesis,
            {"INSUFFICIENT_INFORMATION": "Insufficient information"},
        )
        with db.tx():
            db.run(
                "INSERT INTO assessment_messages(assessment_id, seq, speaker, kind, text, question_id, engine_ref, reasoning_json, created_at) "
                "VALUES(?, (SELECT COALESCE(MAX(seq),0)+1 FROM assessment_messages WHERE assessment_id=?), ?, ?, ?, ?, ?, ?, ?)",
                session_id,
                session_id,
                "clinician",
                "closing",
                closing,
                None,
                None,
                db.jdump({"clinician_id": clinician_id, "clinician_name": clinician_name}),
                db.now(),
            )
            db.run(
                """UPDATE assessments SET state='complete', end_reason='clinician_ended', engine_end_reason='clinician_stop',
                   current_question_id=NULL, reconnecting=0, closing_text=?, handoff_json=?, stopped_early=1,
                   clinician_intervening=0, intervening_clinician_id=NULL, completed_at=? WHERE id=?""",
                closing,
                db.jdump(handoff),
                db.now(),
                session_id,
            )
    else:
        try:
            adapter = core.adapter("therapy")
            if hasattr(adapter, "sessions") and record["engine_ref"]:
                adapter.sessions.pop(record["engine_ref"], None)
        except Exception:  # noqa: BLE001
            pass
        agenda = db.jload(record["agenda_json"], {}) or {}
        has_patient_msg = bool(db.one("SELECT 1 FROM therapy_messages WHERE session_id=? AND speaker='patient'", session_id))
        summary = {
            "focus": agenda.get("goal", ""),
            "homework": [],
            "next_topics": ["Clinician follow-up recommended"],
            "delivered": [],
            "ended_by_clinician": True,
            "note": f"This session was ended by your clinician ({clinician_name}).",
            "empty": not has_patient_msg,
        }
        with db.tx():
            db.run(
                """UPDATE therapy_sessions SET state='complete', summary_json=?, completed_at=?,
                   reconnecting=0, clinician_intervening=0, intervening_clinician_id=NULL WHERE id=?""",
                db.jdump(summary),
                db.now(),
                session_id,
            )
        if has_patient_msg and db.one("SELECT 1 FROM therapy_state WHERE patient_id=?", patient["id"]):
            sessions = db.jload(
                (db.one("SELECT sessions_json FROM therapy_state WHERE patient_id=?", patient["id"]) or {"sessions_json": "[]"})["sessions_json"],
                [],
            )
            sessions.append({
                "timestamp": time.time(),
                "goal": summary["focus"],
                "delivered_interventions": [],
                "assigned_homework": [],
                "next_session_topics": summary["next_topics"],
                "turn_count": db.one("SELECT COUNT(*) AS n FROM therapy_messages WHERE session_id=? AND speaker='patient'", session_id)["n"],
                "end_reason": "clinician_ended",
                "state_patch_status": "clinician_ended",
            })
            state = core.patient_record(patient["id"])["therapy_state"]
            core.save_therapy_state(patient["id"], state, sessions)

    db.audit(clinician_id, "monitoring.end_session", session_id)
    return monitoring_session(clinician_id, kind, session_id)
