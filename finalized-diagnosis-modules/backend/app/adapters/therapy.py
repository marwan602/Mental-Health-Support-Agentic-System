"""Therapy adapters. live = integration.therapy_runner.TherapySession (kept in this process while the session runs).
fixture = a scripted session that follows the same phases and produces the same StatePatch shape, standing in for the whole
module while no provider keys are present. The fixture is stateless (it reads the stored history), so it survives restarts."""
import copy
import re
import uuid
from typing import Optional

from .. import config
from ..ports import EngineError, TherapyFinish, TherapyStart, TherapyTurn

PHASES = {"CHECK_IN": "check_in", "EXPLAIN_AGENDA": "agenda", "WORK": "practice", "CLOSING": "wrap_up"}


def apply_patch(state: dict, patch: dict) -> dict:
    """Same merge rules as the engine's apply_state_patch, for patches the app applies itself (fixture mode)."""
    updated = copy.deepcopy(state)
    tsp = updated.setdefault("therapy_specific_parameters", {})
    hw = tsp.setdefault("homework", [])
    for h in patch.get("homework_updates", []):
        task = (h.get("task") or "").strip()
        if not task:
            continue
        for item in hw:
            a, b = task.lower(), item.get("task", "").lower()
            if a in b or b in a:
                item["status"] = h["status"]
                break
        else:
            hw.append({"task": task, "status": h["status"]})
    key_map = {"automatic_thoughts": "thought", "core_beliefs": "belief", "target_activities": "activity", "avoidance_patterns": "pattern"}
    for t in patch.get("therapy_updates", []):
        bucket = tsp.setdefault(t["therapy"], {}).setdefault(t["category"], [])
        bucket.append({key_map.get(t["category"], "text"): t["text"], "status": t["status"], "reframe": t.get("reframe", "")})
    for key, field in (("new_goals", "goals"), ("new_coping_strategies", "coping_strategies")):
        have = updated.setdefault(field, [])
        for v in patch.get(key, []):
            if v.strip() and v.strip().casefold() not in {x.casefold() for x in have}:
                have.append(v.strip())
    if patch.get("risk_history_note"):
        updated.setdefault("risk_history_notes", []).append(patch["risk_history_note"])
    return updated


def _retryable(exc: Exception) -> bool:
    return bool(re.search(r"\b(?:429|500|502|503|504)\b|timed? ?out|unavailable|quota|rate[- ]?limit|RESOURCE_EXHAUSTED|overloaded|network error|read operation|connection (?:reset|aborted|refused|error)|ReadTimeout|ConnectError|RemoteProtocolError|DeadlineExceeded", str(exc), re.I))


class FixtureTherapy:
    mode = "fixture"

    def start(self, record, previous_summary, number, plan_week) -> TherapyStart:
        from .. import faults
        faults.hit("therapy_start")
        name = record["demographics"]["name"].split()[0]
        focus = (plan_week or {}).get("focus") or "How you have been feeling"
        greeting = (f"Hi {name}, I’m glad you’re here. How have you been feeling since we last spoke?" if number > 1 else
                    f"Hi {name}, welcome to your first session. Before we begin, how are you feeling right now?")
        agenda = {"goal": f"Work on: {focus}", "patient_summary": "Take one gentle step forward today", "patient_quote": "Small steady steps still move forward.", "objectives": [
            {"phase": "CHECK_IN", "title": "Check in on how you are", "task": "Hear how the week has been.", "intervention": "NONE"},
            {"phase": "EXPLAIN_AGENDA", "title": "Agree today's focus", "task": "Agree what to work on together.", "intervention": "NONE"},
            {"phase": "WORK", "title": focus, "task": (plan_week or {}).get("summary", ""), "intervention": "NONE"},
            {"phase": "CLOSING", "title": "Agree a practice for the week", "task": "Settle one small practice.", "intervention": "NONE"}]}
        reasoning = {
            "stage": "session_start",
            "mode": "fixture",
            "phase": "check_in",
            "session_control": "CONTINUE",
            "next_action": f"Open Session {number} warmly and check in before introducing '{focus}'.",
            "effective_goal": agenda["goal"],
            "intervention_id": None,
            "intervention_status": "none",
            "events": [],
        }
        return TherapyStart(ref=uuid.uuid4().hex, greeting=greeting, agenda=agenda, reasoning=reasoning)

    def reply(self, ref, text, history) -> TherapyTurn:
        from .. import faults
        faults.hit("therapy")
        n = sum(1 for m in history if m["speaker"] == "patient")        # includes this reply (already stored)
        focus = "today's focus"
        for m in history:
            if m.get("meta", {}).get("focus"):
                focus = m["meta"]["focus"]
        homework = next((m["meta"]["homework"] for m in history if m.get("meta", {}).get("homework")), "one small step")
        from ..safety import is_crisis
        if is_crisis(text):
            phase = "check_in" if n <= 1 else "agenda"
            return TherapyTurn(
                state="awaiting_reply",
                phase=phase,
                session_control="CONTINUE",
                safety_triggered=True,
                text="I’m really glad you told me. What you’re feeling matters, and you don’t have to carry it alone. Please reach out to someone now: Crisis Help is at the top of your screen, and you can call 123 or 16328. I’ve also let your clinician know. Are you safe right now?",
                reasoning={
                    "stage": "therapy_turn",
                    "mode": "fixture",
                    "phase": phase,
                    "session_control": "CONTINUE",
                    "intervention_id": None,
                    "intervention_status": "paused",
                    "safety_triggered": True,
                    "next_action": "Crisis wording detected — acknowledge distress calmly, provide immediate emergency resources, and alert clinician.",
                    "events": [{"event": "CRISIS_HELP_SHOWN", "turn": n}],
                },
            )
        snippet = text.strip().split(".")[0][:80]
        script = {
            1: ("Thank you for telling me that. It sounds like it has not been easy. What stood out most for you this week?", "check_in", "CONTINUE", "NONE",
                "Reflect what the patient shared during check-in and invite one concrete highlight from the week."),
            2: (f"That helps me see where you are. Today I would suggest we spend our time on {focus.lower()}. Does that feel like the right focus for you?", "agenda", "CONTINUE", "NONE",
                f"Transition from check-in to collaborative agenda setting around '{focus}'."),
            3: (f"Good, let’s begin. Think of a recent moment that fits what you just said, “{snippet}”. What was going through your mind, and what did you feel?", "practice", "CONTINUE", "guided_exercise",
                "Anchor therapeutic work in a concrete recent episode to identify thoughts and feelings."),
            4: ("Let’s look at that together. What evidence do you notice for that thought, and what might a kinder, more balanced view be?", "practice", "CONTINUE", "guided_exercise",
                "Guide cognitive restructuring by examining supporting evidence and exploring a balanced alternative."),
            5: (f"You did real work today. For this week, would you be willing to try this: {homework.lower()}?", "wrap_up", "WRAP_UP", "NONE",
                f"Begin wrapping up the session and confirm a concrete between-session practice: '{homework}'."),
        }
        if n in script:
            reply, phase, ctl, itv, next_action = script[n]
            reasoning = {
                "stage": "therapy_turn",
                "mode": "fixture",
                "phase": phase,
                "session_control": ctl,
                "intervention_id": itv if itv != "NONE" else None,
                "intervention_status": "ongoing" if itv != "NONE" else "none",
                "safety_triggered": False,
                "next_action": next_action,
                "effective_goal": f"Work on: {focus}",
                "events": [{"event": "ACTIVE", "intervention": itv, "turn": n}] if itv != "NONE" else [],
            }
            return TherapyTurn(state="awaiting_reply", text=reply, phase=phase, session_control=ctl, intervention=itv, reasoning=reasoning)
        return TherapyTurn(
            state="complete",
            text="Thank you for today. We will start next time with how the practice went. Take care of yourself until then.",
            phase="wrap_up",
            session_control="END_SESSION",
            reasoning={
                "stage": "therapy_turn",
                "mode": "fixture",
                "phase": "wrap_up",
                "session_control": "END_SESSION",
                "intervention_id": None,
                "intervention_status": "completed",
                "safety_triggered": False,
                "next_action": "Conclude the session warmly and reinforce continuity into the next session.",
                "effective_goal": f"Work on: {focus}",
                "events": [],
            },
        )

    def finish(self, ref, record, history, number) -> TherapyFinish:
        meta = {}
        for m in history:
            meta.update(m.get("meta", {}))
        focus, homework = meta.get("focus", "this session's focus"), meta.get("homework", "")
        patient_turns = [m for m in history if m["speaker"] == "patient"]
        patch = {"homework_updates": ([{"task": homework, "status": "assigned"}] if homework and len(patient_turns) >= 4 else []),
                 "new_coping_strategies": ["Paced breathing before responding"] if len(patient_turns) >= 4 else [],
                 "next_session_topics": ["How the practice went"] if patient_turns else [],
                 "therapy_updates": ([{"therapy": "CBT", "category": "automatic_thoughts", "text": patient_turns[2]["text"][:140],
                                       "status": "identified", "reframe": ""}] if len(patient_turns) >= 4 else [])}
        state = apply_patch(record["therapy_state"], patch)
        return TherapyFinish(therapy_state=state, state_patch=patch, archive={"history": history, "state_patch": patch, "state_patch_status": "ok"},
                             homework=[h["task"] for h in patch["homework_updates"]], next_topics=patch["next_session_topics"],
                             delivered=["Guided thought exercise"] if len(patient_turns) >= 3 else [], goal=f"Work on: {focus}")

    def alive(self, ref) -> bool:
        return True

    def restore(self, ref, record, previous_summary, agenda, history) -> bool:
        return True


class EngineTherapy:
    mode = "live"

    def __init__(self):
        config.engine_paths()
        missing = config.missing_keys("therapy", "live")
        if missing:
            raise EngineError("MISSING_KEYS", "Missing API key(s): " + ", ".join(missing))
        self.sessions: dict[str, object] = {}

    def _wrap(self, exc: Exception) -> EngineError:
        text = str(exc)
        from .assessment import DAILY_MESSAGE, DAILY_QUOTA
        if DAILY_QUOTA.search(text):
            return EngineError("PROVIDER_QUOTA_DAILY", DAILY_MESSAGE)
        if isinstance(exc, RuntimeError) and "already ended" in text:
            return EngineError("SESSION_COMPLETE", text)
        if isinstance(exc, ValueError):
            return EngineError("INVALID_INPUT", text)
        return EngineError("PROVIDER_UNAVAILABLE" if _retryable(exc) else "ENGINE_FAILED", f"{type(exc).__name__}: {text[:200]}", retryable=_retryable(exc))

    def start(self, record, previous_summary, number, plan_week) -> TherapyStart:
        from integration.therapy_runner import TherapySession
        try:
            extra = {}
            if config.env_model("HAWEN_THERAPY_NVIDIA_MODEL"):
                extra["nvidia_model"] = config.env_model("HAWEN_THERAPY_NVIDIA_MODEL")
            if config.env_model("HAWEN_THERAPY_REASONING_MODEL"):
                extra["reasoning_model"] = config.env_model("HAWEN_THERAPY_REASONING_MODEL")
            if config.env_model("HAWEN_THERAPY_GEMMA_MODEL"):
                extra["gemma_model"] = config.env_model("HAWEN_THERAPY_GEMMA_MODEL")
            session = TherapySession(record, previous_session_summary=previous_summary or None, **extra)
            res = session.start()
        except Exception as exc:  # noqa: BLE001
            raise self._wrap(exc) from exc
        ref = uuid.uuid4().hex
        self.sessions[ref] = session
        plan = res["session_plan"]
        agenda = {"goal": plan.get("session_goal", ""), "patient_summary": plan.get("patient_summary", ""), "patient_quote": plan.get("patient_quote", ""), "objectives": [
            {"phase": o.get("phase", "WORK"), "title": o.get("title", ""), "task": o.get("task", ""), "intervention": o.get("intervention", "NONE")}
            for o in plan.get("session_objectives", [])]}
        reasoning = {
            "stage": "session_start",
            "mode": "live",
            "phase": "check_in",
            "session_control": "CONTINUE",
            "next_action": "Built individualized session plan from treatment plan and patient history.",
            "effective_goal": agenda["goal"],
            "planned_objectives": [o["title"] for o in agenda["objectives"] if o.get("title")],
        }
        return TherapyStart(ref=ref, greeting=res["text"], agenda=agenda, reasoning=reasoning)

    def reply(self, ref, text, history) -> TherapyTurn:
        session = self.sessions.get(ref)
        if session is None:
            raise EngineError("SESSION_LOST", "The live session is no longer in memory.")
        prior_history = history[:-1] if history else []
        dialogue_history = getattr(session, "dialogue_history", None)
        if isinstance(dialogue_history, list) and len(prior_history) > len(dialogue_history):
            for message in prior_history[len(dialogue_history):]:
                speaker = message.get("speaker")
                content = (message.get("text") or "").strip()
                if not content:
                    continue
                if speaker == "clinician":
                    dialogue_history.append({"role": "therapist", "content": f"[Clinician intervened]: {content}"})
                elif speaker == "therapist":
                    dialogue_history.append({"role": "therapist", "content": content})
                else:
                    dialogue_history.append({"role": "patient", "content": content})
        try:
            res = session.submit_reply(text)
        except Exception as exc:  # noqa: BLE001
            raise self._wrap(exc) from exc
        control = res.get("session_control", "CONTINUE")
        intervention = res.get("intervention", "NONE")
        turn = res.get("turn", 1)
        events = getattr(session, "session_state", {}).get("intervention_events", [])
        safety_triggered = any(e.get("event") == "CRISIS_HELP_SHOWN" and e.get("turn") == turn for e in events)
        phase = "wrap_up" if control in ("WRAP_UP", "END_SESSION") else "practice" if intervention != "NONE" else "check_in" if turn <= 1 else "agenda"
        decision = res.get("decision") or {}
        reasoning = {
            "stage": "therapy_turn",
            "mode": "live",
            "phase": phase,
            "session_control": control,
            "next_action": decision.get("next_action") or "",
            "intervention_id": decision.get("intervention_id"),
            "intervention_status": decision.get("intervention_status") or "none",
            "safety_triggered": safety_triggered,
            "effective_goal": res.get("effective_goal") or "",
            "events": res.get("events") or [],
            "model_thinking": res.get("reasoning_trace") or "",
        }
        return TherapyTurn(state=res["state"], text=res["text"], phase=phase, session_control=control, intervention=intervention,
                           safety_triggered=safety_triggered, reasoning=reasoning)

    def finish(self, ref, record, history, number) -> TherapyFinish:
        session = self.sessions.pop(ref, None)
        if session is None:
            raise EngineError("SESSION_LOST", "The live session is no longer in memory.")
        try:
            res = session.finish()
        except Exception as exc:  # noqa: BLE001
            raise self._wrap(exc) from exc
        archive = res.get("session_archive") or {}
        patch = res.get("state_patch") or {}
        updated = res["record"]
        return TherapyFinish(
            therapy_state=updated["therapy_state"], state_patch=patch, archive=archive,
            homework=[h["task"] for h in patch.get("homework_updates", []) if h.get("status") == "assigned"],
            next_topics=patch.get("next_session_topics", []), delivered=list(archive.get("delivered_interventions", [])) or
            sorted({r.get("intervention") for r in archive.get("history", []) if r.get("intervention") not in (None, "NONE")}),
            goal=(archive.get("session_plan") or {}).get("session_goal", ""))

    def alive(self, ref) -> bool:
        return ref in self.sessions

    def restore(self, ref, record, previous_summary, agenda, history) -> bool:
        if not ref or not agenda:
            return False
        from integration.therapy_runner import TherapySession
        try:
            extra = {}
            if config.env_model("HAWEN_THERAPY_NVIDIA_MODEL"):
                extra["nvidia_model"] = config.env_model("HAWEN_THERAPY_NVIDIA_MODEL")
            if config.env_model("HAWEN_THERAPY_REASONING_MODEL"):
                extra["reasoning_model"] = config.env_model("HAWEN_THERAPY_REASONING_MODEL")
            if config.env_model("HAWEN_THERAPY_GEMMA_MODEL"):
                extra["gemma_model"] = config.env_model("HAWEN_THERAPY_GEMMA_MODEL")
            session = TherapySession(record, previous_session_summary=previous_summary or None, **extra)
            session.restore_from_history(agenda, history)
            self.sessions[ref] = session
            return True
        except Exception as exc:  # noqa: BLE001
            print(f"[therapy] restore failed: {exc!r}")
            return False


def build(mode: str):
    return FixtureTherapy() if mode == "fixture" else EngineTherapy()
