"""Module 3 flow: sessions planned and run in the background, summary and homework, state kept between sessions."""
import threading
import time

from . import config, core, db, plan_service, plan_text
from .adapters.therapy import PHASES
from .ports import EngineError


_locks: dict[str, threading.Lock] = {}
_guard = threading.Lock()


def _lock(key: str) -> threading.Lock:
    with _guard:
        return _locks.setdefault(key, threading.Lock())


def _completed(patient_id: str) -> int:
    """Sessions that really happened: a session ended before the patient said anything does not use up a planned session."""
    rows = db.q("SELECT summary_json FROM therapy_sessions WHERE patient_id=? AND state='complete'", patient_id)
    return sum(1 for row in rows if not (db.jload(row["summary_json"], {}) or {}).get("empty"))


def _weeks(patient_id: str, plan=None) -> list[dict]:
    p = plan if plan is not None else plan_service.latest(patient_id)
    if not p or not p["raw_text"]:
        return []
    pv = plan_text.patient_view(plan_text.parse(p["raw_text"]))
    if pv["weeks"]:
        return pv["weeks"]
    if p["decision"] == "approved" and pv.get("next_steps"):
        return [
            {"week": i, "session": i, "focus": s["phase"] or f"Session {i}", "summary": s["text"], "homework": ""}
            for i, s in enumerate(pv["next_steps"], 1)
        ]
    return []


def total_sessions(patient_id: str, plan=None) -> int:
    weeks = _weeks(patient_id, plan=plan)
    return len(weeks) if weeks else 0


def next_session(patient_id: str, plan=None, completed: int | None = None, weeks: list[dict] | None = None) -> dict:
    p = plan if plan is not None else plan_service.latest(patient_id)
    comp = completed if completed is not None else _completed(patient_id)
    number = comp + 1
    wk_list = weeks if weeks is not None else _weeks(patient_id, plan=p)
    week = wk_list[number - 1] if number <= len(wk_list) else None
    status = plan_service.api_status(p)
    active = db.one("SELECT id FROM therapy_sessions WHERE patient_id=? AND state!='complete' AND state!='failed'", patient_id)
    blocked = None
    if status in ("none", "generating", "failed"):
        blocked = "Your plan is not ready yet."
    elif status == "returned":
        blocked = "Your clinician is revising your plan."
    elif not wk_list:
        blocked = "Your clinician needs to review your next-steps plan before therapy sessions can begin."
    elif week is None:
        blocked = "You have completed every planned session."
    return {"number": number, "focus": week["focus"] if week else None, "can_start": blocked is None and not active,
            "reason_blocked": blocked, "active_session_id": active["id"] if active else None}


def start(patient: dict) -> dict:
    with _lock(patient["id"]):
        return _start(patient)


def _start(patient: dict) -> dict:
    info = next_session(patient["id"])
    if info["active_session_id"]:
        raise EngineError("SESSION_ACTIVE", "You already have a session open.")
    if not info["can_start"]:
        raise EngineError("PLAN_NOT_READY", info["reason_blocked"] or "No session available.")
    sid = db.new_id()
    plan = plan_service.latest(patient["id"])
    with db.tx():
        db.run("INSERT INTO therapy_sessions(id, patient_id, plan_id, number, mode, state, created_at) VALUES(?,?,?,?,?,?,?)",
               sid, patient["id"], plan["id"], info["number"], config.THERAPY_MODE, "preparing", db.now())
        job_id = core.create_job("therapy_start", sid)
    core.dispatch_job(job_id)
    db.audit(patient["id"], "therapy.start", sid)
    return view(patient, sid)


def _history(sid: str) -> list[dict]:
    return [{"speaker": m["speaker"], "text": m["text"], "meta": db.jload(m["meta_json"], {}), "id": m["id"]}
            for m in db.q("SELECT * FROM therapy_messages WHERE session_id=? ORDER BY seq", sid)]


def _add(sid: str, speaker: str, text: str, turn_id: str | None = None, meta: dict | None = None) -> int:
    row = db.one(
        "INSERT INTO therapy_messages(session_id, seq, speaker, text, turn_id, meta_json, created_at) "
        "VALUES(?, (SELECT COALESCE(MAX(seq),0)+1 FROM therapy_messages WHERE session_id=?), ?, ?, ?, ?, ?) RETURNING id",
        sid,
        sid,
        speaker,
        text,
        turn_id,
        db.jdump(meta or {}),
        db.now(),
    )
    return int(row["id"])


def _fail_by_session(sid: str, why: str) -> None:
    db.run("UPDATE therapy_sessions SET state='failed', error=?, reconnecting=0 WHERE id=?", why, sid)


def _fail_by_message(message_id: str, why: str) -> None:
    m = db.one("SELECT session_id FROM therapy_messages WHERE id=?", int(message_id))
    if m:
        _fail_by_session(m["session_id"], why)


@core.handler("therapy_start", on_failure=_fail_by_session)
def run_start(sid: str) -> None:
    s = db.one("SELECT * FROM therapy_sessions WHERE id=?", sid)
    if not s or s["state"] != "preparing":
        return
    record = core.patient_record(s["patient_id"])
    weeks = _weeks(s["patient_id"])
    week = weeks[s["number"] - 1] if s["number"] <= len(weeks) else None
    config.engine_paths()
    from integration.patient_record import build_previous_session_summary
    previous = build_previous_session_summary(record) if record.get("sessions") else ""
    try:
        ad = core.adapter("therapy")
        started = core.with_reconnect(lambda: ad.start(record, previous, s["number"], week),
                                      lambda on: db.run("UPDATE therapy_sessions SET reconnecting=? WHERE id=?", int(on), sid))
    except EngineError as err:
        db.run("UPDATE therapy_sessions SET state='failed', error=?, reconnecting=0 WHERE id=?", f"{err.code}: {err.message}", sid)
        return
    meta = {"focus": week["focus"] if week else "", "homework": week["homework"] if week else ""}
    if started.reasoning:
        meta["reasoning"] = started.reasoning
    with db.tx():
        _add(sid, "therapist", started.greeting, meta=meta)
        db.run("UPDATE therapy_sessions SET state='awaiting_reply', engine_ref=?, agenda_json=?, phase='check_in', reconnecting=0 WHERE id=?",
               started.ref, db.jdump(started.agenda), sid)


def reply(patient: dict, sid: str, text: str, turn_id: str) -> dict:
    text = (text or "").strip()
    if not text:
        raise EngineError("INVALID_INPUT", "Write a reply first.")
    from . import care_service
    unsafe = care_service.crisis_wording(text)
    job_id = None
    session_number = None
    duplicate = False
    with db.tx():                                      # check and insert as one step: the same turn from two tabs is stored once
        s = db.one("SELECT * FROM therapy_sessions WHERE id=?", sid)
        if not s or s["patient_id"] != patient["id"]:
            raise EngineError("SESSION_NOT_FOUND", "Session not found.")
        session_number = s["number"]
        if db.one("SELECT 1 FROM therapy_messages WHERE session_id=? AND turn_id=?", sid, turn_id):
            duplicate = True
        elif s["clinician_intervening"]:
            if s["state"] == "complete":
                raise EngineError("SESSION_COMPLETE", "This session is already complete.")
            _add(sid, "patient", text, turn_id, {"safety": True} if unsafe else None)
            db.run("UPDATE therapy_sessions SET state='awaiting_reply', reconnecting=0 WHERE id=?", sid)
        else:
            if s["state"] != "awaiting_reply":
                raise EngineError("QUESTION_MISMATCH", "Wait for the guide to finish.")
            mid = _add(sid, "patient", text, turn_id, {"safety": True} if unsafe else None)
            db.run("UPDATE therapy_sessions SET state='processing', reconnecting=0 WHERE id=?", sid)
            job_id = core.create_job("therapy_turn", str(mid))
    if not duplicate and unsafe:                       # decision D11: the therapist responds, the clinician is told, the UI shows Crisis Help
        care_service.flag(patient["id"], "therapy", f"session {session_number}")
    if job_id:
        core.dispatch_job(job_id)
    return _view(db.one("SELECT * FROM therapy_sessions WHERE id=?", sid))


def _ensure_alive(sid: str, s, ad, exclude_message_id: int | None = None) -> bool:
    """Rehydrate a live TherapySession from saved DB history after a server restart instead of closing it."""
    if ad.alive(s["engine_ref"]):
        return True
    restore_fn = getattr(ad, "restore", None)
    if not restore_fn or not s["engine_ref"]:
        return False
    agenda = db.jload(s["agenda_json"])
    if not agenda:
        return False
    record = core.patient_record(s["patient_id"])
    config.engine_paths()
    from integration.patient_record import build_previous_session_summary
    previous = build_previous_session_summary(record) if record.get("sessions") else ""
    history = [h for h in _history(sid) if exclude_message_id is None or h["id"] != exclude_message_id]
    return bool(restore_fn(s["engine_ref"], record, previous, agenda, history))


def retry(patient: dict, sid: str) -> dict:
    """Recover a failed therapy session without losing the saved patient turn."""
    owned(patient, sid)
    with db.tx():
        s = db.one("SELECT * FROM therapy_sessions WHERE id=?", sid)
        if s["state"] in ("preparing", "processing"):
            return _view(s)
        if s["state"] != "failed":
            raise EngineError("SESSION_RETRY_UNAVAILABLE", "This session does not need a retry.")
        msgs = db.q("SELECT * FROM therapy_messages WHERE session_id=? ORDER BY seq", sid)
        if not msgs:
            db.run("UPDATE therapy_sessions SET state='preparing', error=NULL, reconnecting=0 WHERE id=?", sid)
            job_id = core.create_job("therapy_start", sid)
        elif msgs[-1]["speaker"] == "patient":
            db.run("UPDATE therapy_sessions SET state='processing', error=NULL, reconnecting=0 WHERE id=?", sid)
            job_id = core.create_job("therapy_turn", str(msgs[-1]["id"]))
        else:
            db.run("UPDATE therapy_sessions SET state='processing', error=NULL, reconnecting=0 WHERE id=?", sid)
            job_id = core.create_job("therapy_end", sid)
        out = _view(db.one("SELECT * FROM therapy_sessions WHERE id=?", sid))
    core.dispatch_job(job_id)
    return out


@core.handler("therapy_turn", on_failure=_fail_by_message)
def run_turn(message_id: str) -> None:
    m = db.one("SELECT * FROM therapy_messages WHERE id=?", int(message_id))
    if not m:
        return
    sid = m["session_id"]
    s = db.one("SELECT * FROM therapy_sessions WHERE id=?", sid)
    if s["clinician_intervening"]:
        return
    if db.one("SELECT 1 FROM therapy_messages WHERE session_id=? AND seq>? AND speaker='therapist'", sid, m["seq"]):
        return                                          # already answered (job re-run after a restart)
    ad = core.adapter("therapy")
    if not _ensure_alive(sid, s, ad, exclude_message_id=m["id"]):
        return interrupt(sid)
    history = _history(sid)
    try:
        turn = core.with_reconnect(lambda: ad.reply(s["engine_ref"], m["text"], history),
                                   lambda on: db.run("UPDATE therapy_sessions SET reconnecting=? WHERE id=?", int(on), sid))
    except EngineError as err:
        if err.code == "SESSION_LOST":
            return interrupt(sid)
        db.run("UPDATE therapy_sessions SET state='failed', error=?, reconnecting=0 WHERE id=?", f"{err.code}: {err.message}", sid)
        return
    agenda = db.jload(s["agenda_json"], {})
    work = next((o["title"] for o in agenda.get("objectives", []) if o.get("phase") == "WORK"), "Practice")
    order = ["check_in", "agenda", "practice", "wrap_up"]            # the live module is non-sequential: labels only move forward
    phase = max(turn.phase, s["phase"] or "check_in", key=lambda p: order.index(p) if p in order else 0)
    meta = {"phase": turn.phase, "control": turn.session_control, "intervention": turn.intervention}
    if turn.reasoning:
        meta["reasoning"] = turn.reasoning
    if turn.safety_triggered:
        meta["safety"] = True
        if not db.jload(m["meta_json"], {}).get("safety"):
            from . import care_service
            care_service.flag(s["patient_id"], "therapy", f"session {s['number']}")
    with db.tx():                                      # reply saved and the session reopened in one step: nothing can slip in between
        current = db.one("SELECT clinician_intervening FROM therapy_sessions WHERE id=?", sid)
        if current and current["clinician_intervening"]:
            return
        _add(sid, "therapist", turn.text, meta=meta)
        db.run("UPDATE therapy_sessions SET state=?, phase=?, practice_card=?, reconnecting=0 WHERE id=?",
               "processing" if turn.state == "complete" else "awaiting_reply", phase,
               work if order.index(phase) >= 2 and phase != "wrap_up" else (s["practice_card"] if phase == "wrap_up" else None), sid)
    if turn.state == "complete":
        finish(sid)


def end(patient: dict, sid: str) -> dict:
    s = owned(patient, sid)
    if s["state"] == "complete":
        return view(patient, sid)
    if s["state"] in ("preparing", "processing"):
        raise EngineError("QUESTION_MISMATCH", "Wait a moment, then end the session.")
    db.run("UPDATE therapy_sessions SET state='processing' WHERE id=?", sid)
    core.enqueue("therapy_end", sid)
    return view(patient, sid)


@core.handler("therapy_end", on_failure=_fail_by_session)
def run_end(sid: str) -> None:
    s = db.one("SELECT * FROM therapy_sessions WHERE id=?", sid)
    if s and s["state"] != "complete":
        finish(sid)


def _close_empty(sid: str, s) -> None:
    ad = core.adapter("therapy")
    try:
        ad.finish(s["engine_ref"], core.patient_record(s["patient_id"]), [], s["number"])      # releases a live session; nothing is saved
    except Exception:  # noqa: BLE001
        pass
    agenda = db.jload(s["agenda_json"], {})
    summary = {"focus": agenda.get("goal", ""), "homework": [], "next_topics": [], "delivered": [], "empty": True,
               "note": "This session ended before it began, so it does not count."}
    db.run("UPDATE therapy_sessions SET state='complete', summary_json=?, completed_at=?, reconnecting=0 WHERE id=?", db.jdump(summary), db.now(), sid)


def finish(sid: str) -> None:
    s = db.one("SELECT * FROM therapy_sessions WHERE id=?", sid)
    if not db.one("SELECT 1 FROM therapy_messages WHERE session_id=? AND speaker='patient'", sid):
        return _close_empty(sid, s)
    ad = core.adapter("therapy")
    if not _ensure_alive(sid, s, ad):
        return interrupt(sid)
    record = core.patient_record(s["patient_id"])
    history = _history(sid)
    try:
        done = core.with_reconnect(lambda: ad.finish(s["engine_ref"], record, history, s["number"]), lambda on: None)
    except EngineError as err:
        if err.code == "SESSION_LOST":
            return interrupt(sid)
        db.run("UPDATE therapy_sessions SET state='failed', error=? WHERE id=?", f"{err.code}: {err.message}", sid)
        return
    sessions = record.get("sessions", [])
    sessions.append({"timestamp": time.time(), "goal": done.goal, "delivered_interventions": done.delivered, "assigned_homework": done.homework,
                     "next_session_topics": done.next_topics, "turn_count": sum(1 for h in history if h["speaker"] == "patient"),
                     "state_patch_status": done.archive.get("state_patch_status", "ok")})
    summary = {"focus": done.goal, "homework": done.homework, "next_topics": done.next_topics, "delivered": done.delivered}
    with db.tx():
        core.save_therapy_state(s["patient_id"], done.therapy_state, sessions)
        for task in done.homework:
            db.run("INSERT INTO practices(id, patient_id, session_id, text, done, from_session, created_at) VALUES(?,?,?,?,?,?,?)",
                   db.new_id(), s["patient_id"], sid, task, 0, s["number"], db.now())
        db.run("UPDATE therapy_sessions SET state='complete', summary_json=?, archive_json=?, completed_at=?, reconnecting=0 WHERE id=?",
               db.jdump(summary), db.jdump(done.archive), db.now(), sid)
        if isinstance(done.state_patch, dict) and done.state_patch.get("request_plan_review"):
            reason = (done.state_patch.get("plan_review_reason") or "Post-session review requested.").strip()[:500]
            db.run("UPDATE plans SET decision='pending', rationale=? WHERE id=?",
                   f"Session {s['number']} review requested: {reason}", s["plan_id"])
    db.audit(s["patient_id"], "therapy.complete", sid)


def interrupt(sid: str) -> None:
    """A live session object lived in a process that has since restarted: close the session with the saved turns."""
    s = db.one("SELECT * FROM therapy_sessions WHERE id=?", sid)
    agenda = db.jload(s["agenda_json"], {})
    summary = {"focus": agenda.get("goal", ""), "homework": [], "next_topics": ["Pick up where we left off"], "delivered": [],
               "note": "This session was saved when the app restarted.",
               "empty": not db.one("SELECT 1 FROM therapy_messages WHERE session_id=? AND speaker='patient'", sid)}
    db.run("UPDATE therapy_sessions SET state='complete', summary_json=?, completed_at=?, reconnecting=0 WHERE id=?", db.jdump(summary), db.now(), sid)
    sessions = db.jload((db.one("SELECT sessions_json FROM therapy_state WHERE patient_id=?", s["patient_id"]) or {"sessions_json": "[]"})["sessions_json"], [])
    sessions.append({"timestamp": time.time(), "goal": summary["focus"], "delivered_interventions": [], "assigned_homework": [],
                     "next_session_topics": summary["next_topics"], "turn_count": 0, "state_patch_status": "interrupted"})
    state = core.patient_record(s["patient_id"])["therapy_state"]
    core.save_therapy_state(s["patient_id"], state, sessions)


def owned(patient: dict, sid: str):
    s = db.one("SELECT * FROM therapy_sessions WHERE id=?", sid)
    if not s or s["patient_id"] != patient["id"]:
        raise EngineError("SESSION_NOT_FOUND", "Session not found.")
    return s


def view(patient: dict, sid: str) -> dict:
    s = owned(patient, sid)
    return _view(s)


def _view(s) -> dict:
    msgs = db.q("SELECT * FROM therapy_messages WHERE session_id=? ORDER BY seq", s["id"])
    last_patient = next((i for i in range(len(msgs) - 1, -1, -1) if msgs[i]["speaker"] == "patient"), None)
    latest_turn = msgs[last_patient:] if last_patient is not None else []
    agenda = db.jload(s["agenda_json"])
    clinician_name = None
    if s["intervening_clinician_id"]:
        clinician_row = db.one("SELECT name FROM users WHERE id=?", s["intervening_clinician_id"])
        clinician_name = clinician_row["name"] if clinician_row else None
    serialized_messages = []
    for m in msgs:
        item = {"speaker": m["speaker"], "text": m["text"]}
        if m["speaker"] == "clinician":
            clinician_meta = db.jload(m["meta_json"], {}) or {}
            if clinician_meta.get("clinician_name"):
                item["clinician_name"] = clinician_meta["clinician_name"]
        serialized_messages.append(item)
    fb_row = db.one("SELECT rating, note FROM session_feedback WHERE session_id=?", s["id"]) if s["state"] == "complete" else None
    return {"session_id": s["id"], "number": s["number"], "state": s["state"], "reconnecting": bool(s["reconnecting"]),
            "agenda": {"goal": agenda["goal"], "patient_summary": agenda.get("patient_summary", ""), "patient_quote": agenda.get("patient_quote", ""), "objectives": [{"phase": o["phase"], "title": o["title"]} for o in agenda["objectives"]]} if agenda else None,
            "phase": s["phase"] or "check_in", "messages": serialized_messages,
            "practice_card": {"title": s["practice_card"]} if s["practice_card"] else None,
            "summary": db.jload(s["summary_json"]), "error": s["error"] if s["state"] == "failed" else None,
            "can_retry": s["state"] == "failed",
            "clinician_intervening": bool(s["clinician_intervening"]),
            "intervening_clinician_name": clinician_name,
            "safety_triggered": any(db.jload(m["meta_json"], {}).get("safety") for m in latest_turn),
            "feedback": {"rating": fb_row["rating"], "note": fb_row["note"]} if fb_row else None}


def overview(patient: dict) -> dict:
    from . import care_service
    pid = patient["id"]
    sessions = [x for x in db.q("SELECT * FROM therapy_sessions WHERE patient_id=? ORDER BY number, created_at", pid)
                if not (db.jload(x["summary_json"], {}) or {}).get("empty")]
    plan = plan_service.latest(pid)
    weeks = _weeks(pid, plan=plan)
    comp = sum(1 for x in sessions if x["state"] == "complete")
    info = next_session(pid, plan=plan, completed=comp, weeks=weeks)
    return {"sessions": [{"session_id": s["id"], "number": s["number"], "state": s["state"],
                          "focus": weeks[s["number"] - 1]["focus"] if s["number"] <= len(weeks) else "",
                          "patient_summary": (db.jload(s["agenda_json"], {}) or {}).get("patient_summary", ""),
                          "completed_at": s["completed_at"]} for s in sessions],
            "next_session": {k: info[k] for k in ("number", "focus", "can_start", "reason_blocked")},
            "active_session_id": info["active_session_id"],
            "total_sessions": len(weeks),
            "completed_sessions": comp,
            "checkin_completed_this_week": care_service.checkin_completed_this_week(pid)}
