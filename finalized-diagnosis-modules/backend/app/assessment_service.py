"""Module 1 flow: start, reply, end, results, and the hand-off to plan generation."""
import re
import threading
import uuid

from . import config, core, db
from .adapters.assessment import END_REASON_MAP, SCOPE_BLOCK, STOP_PHRASE
from .ports import EngineError, TurnResult

CATEGORY = {  # patient-facing wording (spec §5.5); clinician sign-off recommended
    "MDD_SINGLE": "Depression-related symptoms", "MDD_RECURRENT": "Depression-related symptoms", "PDD": "Depression-related symptoms",
    "OTHER_SPECIFIED_DEPRESSION": "Depression-related symptoms", "UNSPECIFIED_DEPRESSION": "Depression-related symptoms",
    "BIPOLAR_DEPRESSED": "Mood-related symptoms", "ADJUSTMENT_DEPRESSED": "Low mood linked to recent stress",
    "NORMAL_GRIEF": "Feelings linked to grief", "GAD_NO_DEPRESSION": "Anxiety-related symptoms",
    "PMDD": "Mood changes linked to your cycle", "SUBSTANCE_INDUCED": "Symptoms that need a closer look",
    "MEDICAL_CONDITION": "Symptoms that need a closer look", "NO_DISORDER": "No clear pattern of concern",
    "INSUFFICIENT_INFORMATION": "Not enough to go on yet",
}
_LABEL_SENTENCE = re.compile(r"\b(?:disorders?|depressive|bipolar|dysthymi\w*|diagnos\w*|MDD|PMDD|GAD|clinical depression|you (?:may|might|could) (?:be|have)\b[^.]*\b(?:depress\w*|anxiety)|adjustment)\b", re.I)


def patient_closing(text: str | None) -> str | None:
    """The closing the patient reads never names a disorder or diagnosis: sentences that do are removed (clinicians see the full text and the
    label in the handoff). If nothing is left, a neutral line is used."""
    if not text:
        return text
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    kept = [x for x in sentences if not _LABEL_SENTENCE.search(x)]
    out = " ".join(kept).strip()
    return out or "We talked about how things have been for you. Some details are still unclear, and a clinician will look at what you shared."


REPLAY_ERROR = "ASSESSMENT_REPLAY_MISMATCH:"
LEGACY_REPLAY_ERROR = "ValueError: Replay differs from the saved dialogue."
REPLAY_RETRY_FAILED = "ASSESSMENT_REPLAY_UNRECOVERABLE: The saved conversation could not be resumed safely."


def _replay_failed(a) -> bool:
    error = a["last_error"] or ""
    return a["state"] == "failed" and (
        error.startswith(REPLAY_ERROR) or (error.startswith("ENGINE_FAILED:") and LEGACY_REPLAY_ERROR in error)
    )


def _is_unrecoverable(a) -> bool:
    return (a["last_error"] or "").startswith("ASSESSMENT_REPLAY_UNRECOVERABLE:")


def _pending_retryable_reply(a):
    if not a or a["state"] not in ("failed", "paused") or _is_unrecoverable(a):
        return None
    if a["state"] == "paused" and a["paused_at"] is None:
        return None
    reply = db.one(
        "SELECT * FROM assessment_replies WHERE assessment_id=? AND question_id=?",
        a["id"],
        a["current_question_id"],
    )
    if reply and reply["status"] in ("failed", "queued"):
        return reply
    return None


CAPABILITIES_QUESTION = re.compile(
    r"(?:^|[.!?]\s+)(?:but )?(?:what can you (?:actually )?help me with|"
    r"what (?:can|do) you do(?: here)?|(?:do|can) you (?:also )?give (?:me )?advice)\?",
    re.I,
)
CAPABILITIES = (
    "I’m Hawen, an AI assessment assistant. I can ask about things like your mood, sleep, "
    "and daily life, then summarize what you share for clinician review. "
    "I can’t diagnose you, give treatment advice, or provide emergency help."
)


QUESTIONNAIRE_ONLY = re.compile(r"\b(?:phq[- ]?[29]|gad[- ]?[27]|questionnaire)\b", re.I)


def qid() -> str:
    return "q_" + uuid.uuid4().hex[:14]


def _add_message(aid: str, speaker: str, kind: str, text: str, question_id: str | None = None,
                 engine_ref: str | None = None, reasoning: dict | None = None) -> None:
    db.run(
        "INSERT INTO assessment_messages(assessment_id, seq, speaker, kind, text, question_id, engine_ref, reasoning_json, created_at) "
        "VALUES(?, (SELECT COALESCE(MAX(seq),0)+1 FROM assessment_messages WHERE assessment_id=?), ?, ?, ?, ?, ?, ?, ?)",
        aid,
        aid,
        speaker,
        kind,
        text,
        question_id,
        engine_ref,
        db.jdump(reasoning) if reasoning is not None else None,
        db.now(),
    )


_start_locks: dict[str, threading.Lock] = {}
_start_guard = threading.Lock()


def _lock(key: str) -> threading.Lock:
    with _start_guard:
        return _start_locks.setdefault(key, threading.Lock())


def start(patient: dict) -> dict:
    with _lock(patient["id"]):
        return _start(patient)


def _start(patient: dict) -> dict:
    current = db.one("SELECT * FROM assessments WHERE patient_id=? AND state IN ('awaiting_reply','processing','paused') ORDER BY created_at DESC LIMIT 1", patient["id"])
    if current:
        return view(current["id"])
    if db.one("SELECT 1 FROM assessments WHERE patient_id=? AND state='complete'", patient["id"]):
        raise EngineError("ASSESSMENT_EXISTS", "You have already completed your assessment.")
    ad = core.adapter("assessment")
    ref, turn = ad.start(patient["name"], int(patient["age"]))
    aid = db.new_id()
    first_q = qid()
    with db.tx():
        db.run("""INSERT INTO assessments(id, patient_id, engine_mode, engine_ref, state, accepted_replies, current_question_id, created_at)
                  VALUES(?,?,?,?,?,?,?,?)""", aid, patient["id"], ad.mode, ref, "awaiting_reply", 0, first_q, db.now())
        _add_message(aid, "interviewer", "opening", turn.text, first_q, turn.engine_question_ref, reasoning=turn.reasoning)
    db.audit(patient["id"], "assessment.start", aid)
    return view(aid)


def _engine_ref_for(aid: str, question_id: str) -> str:
    row = db.one("SELECT engine_ref FROM assessment_messages WHERE assessment_id=? AND question_id=? AND speaker='interviewer'", aid, question_id)
    return row["engine_ref"] if row else ""


def submit(patient: dict, aid: str, question_id: str, text: str, key: str | None, kind: str = "answer") -> dict:
    text = (text or "").strip()
    if kind == "answer" and not text:
        raise EngineError("INVALID_INPUT", "Write a reply first.")
    typed = kind == "answer"
    is_scope_blocked = typed and bool(SCOPE_BLOCK.search(text))
    if typed and not is_scope_blocked:
        config.engine_paths()
        from assessment_component.participation import participation_action
        action = participation_action(text)
        if action in ("stop", "pause"):
            kind = "typed_stop" if action == "stop" else "pause"
        elif CAPABILITIES_QUESTION.search(text):
            kind = "capabilities"
    rid = db.new_id()
    job_id = None
    scope_blocked_reject = False
    scope_blocked_intervening = False
    return_view_early = False
    with db.tx():                                                       # check and insert as one step: two tabs cannot both win
        a = db.one("SELECT * FROM assessments WHERE id=?", aid)
        if not a or a["patient_id"] != patient["id"]:
            raise EngineError("SESSION_NOT_FOUND", "Assessment not found.")
        if a["state"] == "complete":
            raise EngineError("SESSION_COMPLETE", "This assessment is already complete.")
        if a["clinician_intervening"] and typed:
            _add_message(aid, "patient", "clinician_chat", text, None, None)
            db.run("UPDATE assessments SET state='awaiting_reply', reconnecting=0 WHERE id=?", aid)
            scope_blocked_intervening = is_scope_blocked
            return_view_early = True
        elif is_scope_blocked:
            scope_blocked_reject = True
        else:
            if kind == "stop" and a["clinician_intervening"]:
                db.run("UPDATE assessments SET clinician_intervening=0, intervening_clinician_id=NULL WHERE id=?", aid)
                a = db.one("SELECT * FROM assessments WHERE id=?", aid)
            if kind == "stop" and a["state"] == "paused" and a["paused_at"] is None:
                question_id = _restore_question(aid, a["current_question_id"])
                a = db.one("SELECT * FROM assessments WHERE id=?", aid)
            existing = db.one("SELECT * FROM assessment_replies WHERE assessment_id=? AND question_id=?", aid, question_id)
            if existing:
                if existing["text"] != text and typed:
                    raise EngineError("REPLY_CONFLICT", "A different reply was already accepted for this question.")
                if _replay_failed(a):
                    raise EngineError("ASSESSMENT_RETRY_REQUIRED", "Your reply is saved. Use Retry saved reply to continue.")
                if (a["last_error"] or "").startswith("ASSESSMENT_REPLAY_UNRECOVERABLE:"):
                    raise EngineError("ASSESSMENT_REPLAY_UNRECOVERABLE", "Your reply is saved. This conversation could not be resumed. Return to Home.")
                return_view_early = True
            else:
                if a["state"] != "awaiting_reply" or question_id != a["current_question_id"]:
                    raise EngineError("QUESTION_MISMATCH", "Reply to the question currently shown.")
                db.run("INSERT INTO assessment_replies(id, assessment_id, question_id, idempotency_key, kind, text, status, created_at) VALUES(?,?,?,?,?,?,?,?)",
                       rid, aid, question_id, key, kind, text if typed else STOP_PHRASE,
                       "done" if kind in ("pause", "capabilities") else "queued", db.now())
                if typed:
                    _add_message(aid, "patient", "answer", text, question_id)
                if kind == "pause":
                    _add_message(aid, "interviewer", "control", "We can pause here. Your answers are saved. Resume whenever you’re ready.")
                    db.run("UPDATE assessments SET state='paused', paused_at=NULL, last_error=NULL WHERE id=?", aid)
                elif kind == "capabilities":
                    _restore_question(aid, question_id, explanation=CAPABILITIES)
                else:
                    db.run("UPDATE assessments SET state='processing', reconnecting=0 WHERE id=?", aid)
                    job_id = core.create_job("assessment_turn", rid)
    if scope_blocked_reject:
        db.audit(patient["id"], "safety.prescreen_triggered", aid)     # text is neither sent to the engine nor stored
        from . import care_service
        care_service.flag(patient["id"], "assessment")
        raise EngineError("OUT_OF_SCOPE_CONTENT", "Input is outside this assessment's scope.")
    if scope_blocked_intervening:
        db.audit(patient["id"], "safety.prescreen_triggered", aid)
        from . import care_service
        care_service.flag(patient["id"], "assessment", "during clinician intervention")
    if return_view_early:
        return view(aid)
    if job_id:
        core.dispatch_job(job_id)
    return view(aid)


def _restore_question(aid: str, question_id: str, *, explanation: str = "") -> str:
    # Give the browser a fresh reply ID while keeping the engine on its unanswered question.
    ref = _engine_ref_for(aid, question_id)
    original = db.one(
        "SELECT text FROM assessment_messages WHERE assessment_id=? AND engine_ref=? "
        "AND speaker='interviewer' ORDER BY seq LIMIT 1",
        aid, ref,
    )
    text = original["text"]
    if explanation:
        text = explanation + " You can answer the question above whenever you’re ready."
    new_id = qid()
    _add_message(aid, "interviewer", "question", text, new_id, ref)
    db.run("UPDATE assessments SET state='awaiting_reply', current_question_id=? WHERE id=?", new_id, aid)
    return new_id


def resume(patient: dict, aid: str) -> dict:
    owned(patient, aid)
    with db.tx():
        a = db.one("SELECT state, paused_at, current_question_id FROM assessments WHERE id=?", aid)
        if a["state"] == "paused" and a["paused_at"] is None:
            _restore_question(aid, a["current_question_id"])
        elif a["state"] != "awaiting_reply":
            raise EngineError("QUESTION_MISMATCH", "This assessment is not paused by the participant.")
    return view(aid)


def end(patient: dict, aid: str) -> dict:
    a = owned(patient, aid)
    if a["state"] == "complete":
        return view(aid)
    if a["state"] == "processing":
        raise EngineError("QUESTION_MISMATCH", "Wait for the current question to finish.")
    return submit(patient, aid, a["current_question_id"], STOP_PHRASE, None, kind="stop")


def retry_saved_reply(patient: dict, aid: str) -> dict:
    owned(patient, aid)
    with db.tx():
        a = db.one("SELECT * FROM assessments WHERE id=?", aid)
        reply = db.one("SELECT * FROM assessment_replies WHERE assessment_id=? AND question_id=?",
                       aid, a["current_question_id"])
        if a["state"] == "processing" and reply and reply["status"] in ("replay_retry", "queued"):
            return view(aid)
        if _replay_failed(a) and reply and reply["status"] == "failed":
            db.run("UPDATE assessment_replies SET status='replay_retry' WHERE id=?", reply["id"])
            db.run("UPDATE assessments SET state='processing', last_error=NULL, paused_at=NULL, reconnecting=0 WHERE id=?", aid)
            job_id = core.create_job("assessment_turn", reply["id"])
            processing = view(aid)
        elif _pending_retryable_reply(a):
            db.run("UPDATE assessment_replies SET status='queued' WHERE id=?", reply["id"])
            db.run("UPDATE assessments SET state='processing', last_error=NULL, paused_at=NULL, reconnecting=0 WHERE id=?", aid)
            job_id = core.create_job("assessment_turn", reply["id"])
            processing = view(aid)
        else:
            raise EngineError("ASSESSMENT_REPLAY_UNRECOVERABLE", "There is no saved reply to retry. Return to Home.")
    core.dispatch_job(job_id)
    return processing


def _displayed_engine_prefix(aid: str, pending_ref: str) -> list:
    # Local pause/capability messages and their question aliases never enter the engine.
    rows = db.q(
        "SELECT speaker, kind, text, question_id, engine_ref FROM assessment_messages "
        "WHERE assessment_id=? ORDER BY seq", aid,
    )
    replies = {row["question_id"]: row for row in db.q(
        "SELECT question_id, kind, text, status FROM assessment_replies WHERE assessment_id=?", aid
    )}
    displayed = []
    refs = set()
    ref = None
    for row in rows:
        if row["speaker"] == "interviewer" and row["engine_ref"]:
            ref = row["engine_ref"]
            if ref not in refs:
                refs.add(ref)
                displayed.append({"speaker": "interviewer", "message_id": ref, "text": row["text"]})
                if ref == pending_ref:
                    return displayed
        elif row["speaker"] == "patient":
            reply = replies.get(row["question_id"])
            if reply and reply["status"] == "done" and reply["kind"] == "answer" and ref:
                displayed.append({"speaker": "patient", "message_id": f"m{len(displayed) + 1:04}", "text": row["text"]})
    return []


def owned(patient: dict, aid: str):
    a = db.one("SELECT * FROM assessments WHERE id=?", aid)
    if not a or a["patient_id"] != patient["id"]:
        raise EngineError("SESSION_NOT_FOUND", "Assessment not found.")
    return a


def _fail_turn(reply_id: str, why: str) -> None:
    r = db.one("SELECT assessment_id, status FROM assessment_replies WHERE id=?", reply_id)
    if r:
        if r["status"] == "replay_retry":
            with db.tx():
                db.run("UPDATE assessment_replies SET status='failed' WHERE id=?", reply_id)
                db.run("UPDATE assessments SET state='failed', last_error=?, reconnecting=0 WHERE id=?",
                       REPLAY_RETRY_FAILED, r["assessment_id"])
        else:
            with db.tx():
                db.run("UPDATE assessment_replies SET status='failed' WHERE id=?", reply_id)
                db.run("UPDATE assessments SET state='failed', last_error=?, reconnecting=0 WHERE id=?", why, r["assessment_id"])


@core.handler("assessment_turn", on_failure=_fail_turn)
def run_turn(reply_id: str) -> None:
    r = db.one("SELECT * FROM assessment_replies WHERE id=?", reply_id)
    if not r or r["status"] == "done":
        return
    a = db.one("SELECT * FROM assessments WHERE id=?", r["assessment_id"])
    if a["clinician_intervening"]:
        db.run("UPDATE assessment_replies SET status='done' WHERE id=?", reply_id)
        return
    ad = core.adapter_for_assessment(a["engine_mode"])
    qref = _engine_ref_for(a["id"], r["question_id"])

    recovering = r["status"] == "replay_retry"

    def call() -> TurnResult:
        try:
            if recovering:
                prefix = _displayed_engine_prefix(a["id"], qref)
                return ad.retry_displayed_reply(a["engine_ref"], qref, r["text"], prefix)
            if r["kind"] == "stop":
                return ad.stop(a["engine_ref"], qref)
            return ad.reply(a["engine_ref"], qref, r["text"])
        except EngineError as err:
            if r["kind"] in ("stop", "typed_stop") and err.code in (
                "ENGINE_TIMEOUT", "PROVIDER_UNAVAILABLE", "PROVIDER_QUOTA", "PROVIDER_QUOTA_DAILY"
            ):
                db.audit(a["patient_id"], "assessment.stop_provider_unavailable", a["id"])
                return _stop_without_review(a)
            raise

    def flag(on: bool) -> None:
        db.run("UPDATE assessments SET reconnecting=? WHERE id=?", int(on), a["id"])

    try:
        result = core.with_reconnect(call, flag)
    except EngineError as err:
        if recovering:
            db.audit(a["patient_id"], "assessment.replay_retry_failed", a["id"])
            with db.tx():
                db.run("UPDATE assessments SET state='failed', last_error=?, reconnecting=0 WHERE id=?",
                       REPLAY_RETRY_FAILED, a["id"])
                db.run("UPDATE assessment_replies SET status='failed' WHERE id=?", reply_id)
            return
        if err.code == "PROVIDER_QUOTA_DAILY":                 # not worth waiting on: keep the answer and resume when the patient returns later
            db.run("UPDATE assessments SET state='paused', last_error=?, reconnecting=0, paused_at=? WHERE id=?", f"{err.code}: {err.message}", db.now(), a["id"])
            return
        db.run("UPDATE assessments SET state='failed', last_error=?, reconnecting=0 WHERE id=?", f"{err.code}: {err.message}", a["id"])
        db.run("UPDATE assessment_replies SET status='failed' WHERE id=?", reply_id)
        return
    with db.tx():
        current = db.one("SELECT clinician_intervening FROM assessments WHERE id=?", a["id"])
        db.run("UPDATE assessment_replies SET status='done' WHERE id=?", reply_id)
        if current and current["clinician_intervening"]:
            return
        if result.state == "complete":
            _complete(a, result)
        else:
            nq = qid()
            _add_message(a["id"], "interviewer", "question", result.text, nq, result.engine_question_ref, reasoning=result.reasoning)
            db.run("UPDATE assessments SET state='awaiting_reply', accepted_replies=?, current_question_id=?, reconnecting=0 WHERE id=?",
                   result.accepted_replies, nq, a["id"])
    if result.state == "complete":
        after_complete(a["id"])


def _stop_without_review(a) -> TurnResult:
    config.engine_paths()
    from assessment_component.handoff import build_handoff, empty_notes

    closing = "Of course. We can stop here. Your answers are saved. An assessment summary wasn’t available."
    source = {"protocol": "hawen-participant-stop", "case_id": a["id"], "run_id": a["engine_ref"],
              "interview_finished_at": db.now(), "stop_reason": "patient_stop"}
    synthesis = {"provisional_label": "INSUFFICIENT_INFORMATION", "supporting_finding_ids": [],
                 "alternatives": [], "missing_information": ["The assessment ended before review could finish."],
                 "reviewed_gaps": []}
    handoff = build_handoff(source, empty_notes(), [], [], synthesis,
                            {"INSUFFICIENT_INFORMATION": "Insufficient information"})
    return TurnResult("complete", closing, None, a["accepted_replies"] + 1, "patient_stop", handoff)


def _complete(a, result: TurnResult) -> None:
    mapped = END_REASON_MAP.get(result.end_reason or "", result.end_reason or "completed")
    _add_message(a["id"], "interviewer", "closing", result.text, reasoning=result.reasoning)
    db.run("""UPDATE assessments SET state='complete', end_reason=?, engine_end_reason=?, accepted_replies=?, current_question_id=NULL,
              reconnecting=0, closing_text=?, handoff_json=?, stopped_early=?, completed_at=? WHERE id=?""",
           mapped, result.end_reason, result.accepted_replies, result.text, db.jdump(result.handoff),
           int(mapped == "participant_stop"), db.now(), a["id"])


def after_complete(aid: str) -> None:
    """Hand-off to module 2: if the clinical gate allows, start the plan automatically."""
    a = db.one("SELECT * FROM assessments WHERE id=?", aid)
    handoff = db.jload(a["handoff_json"], {})
    db.run(
        "INSERT INTO therapy_state(patient_id, state_json, sessions_json) VALUES(?,?,?) ON CONFLICT(patient_id) DO NOTHING",
        a["patient_id"],
        db.jdump(_empty_state()),
        "[]",
    )
    db.audit(a["patient_id"], "assessment.complete", aid)
    if core.clinical_gate(handoff):
        return
    from . import plan_service
    plan_service.create(a["patient_id"], aid)


def _empty_state() -> dict:
    config.engine_paths()
    from integration.patient_record import empty_therapy_state
    return empty_therapy_state()


RESUME_AFTER_SECONDS = 300


def _maybe_resume(a) -> bool:
    """A paused assessment (provider's daily limit) is retried when the patient comes back after a few minutes."""
    from datetime import datetime, timezone
    if not a or a["state"] != "paused" or not a["paused_at"]:
        return False
    if (datetime.now(timezone.utc) - datetime.fromisoformat(a["paused_at"])).total_seconds() < RESUME_AFTER_SECONDS:
        return False
    aid = a["id"]
    reply = db.one("SELECT id FROM assessment_replies WHERE assessment_id=? AND status='queued' ORDER BY created_at DESC LIMIT 1", aid)
    job_id = None
    resumed = False
    with db.tx():
        cur = db.run("UPDATE assessments SET state='processing', paused_at=NULL WHERE id=? AND state='paused'", aid)
        if cur.rowcount:
            resumed = True
            if reply:
                job_id = core.create_job("assessment_turn", reply["id"])
    if job_id:
        core.dispatch_job(job_id)
    return resumed


def view(aid: str) -> dict:
    a = db.one("SELECT * FROM assessments WHERE id=?", aid)
    if a and a["state"] == "paused" and a["paused_at"] and _maybe_resume(a):
        a = db.one("SELECT * FROM assessments WHERE id=?", aid)
    msgs = db.q("SELECT * FROM assessment_messages WHERE assessment_id=? ORDER BY seq", aid)
    question = None
    if a["state"] in ("awaiting_reply", "processing") and a["current_question_id"]:
        last = [m for m in msgs if m["question_id"] == a["current_question_id"]]
        if last and a["state"] == "awaiting_reply":
            question = {"question_id": a["current_question_id"], "seq": sum(1 for m in msgs if m["speaker"] == "interviewer"), "text": last[-1]["text"]}
    result = None
    if a["state"] == "complete":
        handoff = db.jload(a["handoff_json"], {})
        label = (handoff.get("assessment") or {}).get("primary_label")
        gate = core.clinical_gate(handoff)
        plan = db.one("SELECT status FROM plans WHERE assessment_id=?", aid)
        result = {"title": CATEGORY.get(label or "INSUFFICIENT_INFORMATION", "Not enough to go on yet"), "summary": patient_closing(a["closing_text"]),
                  "provisional": True, "not_diagnosis_notice": "This is not a confirmed clinical diagnosis.",
                  "plan_available": not gate, "stopped_early": bool(a["stopped_early"]),
                  "plan_status": plan["status"] if plan else ("generating" if not gate else "none")}
    paused = a["state"] == "paused"
    provider_paused = paused and a["paused_at"] is not None
    can_retry = bool(_replay_failed(a) or _pending_retryable_reply(a))
    clinician_name = None
    if a["intervening_clinician_id"]:
        clinician_row = db.one("SELECT name FROM users WHERE id=?", a["intervening_clinician_id"])
        clinician_name = clinician_row["name"] if clinician_row else None
    serialized_messages = []
    for m in msgs:
        if m["kind"] == "closing":
            continue
        item = {"speaker": m["speaker"], "text": m["text"], "question_id": m["question_id"]}
        if m["speaker"] == "clinician":
            clinician_meta = db.jload(m["reasoning_json"], {}) or {}
            if clinician_meta.get("clinician_name"):
                item["clinician_name"] = clinician_meta["clinician_name"]
        serialized_messages.append(item)
    return {"assessment_id": aid, "state": "failed" if provider_paused else a["state"], "reconnecting": bool(a["reconnecting"]), "question": question,
            "messages": serialized_messages,
            "accepted_replies": a["accepted_replies"], "end_reason": a["end_reason"],
            "closing_text": patient_closing(a["closing_text"]), "result": result,
            "info_request": a["info_request"],
            "clinician_intervening": bool(a["clinician_intervening"]),
            "intervening_clinician_name": clinician_name,
            "error": a["last_error"] if a["state"] in ("failed", "paused") else None, "paused": paused,
            "can_retry": can_retry,
            "replay_action": ("retry" if can_retry else "home"
                              if _is_unrecoverable(a) else None)}
