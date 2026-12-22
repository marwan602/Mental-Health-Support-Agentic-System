"""Assessment adapters. Three modes: live (GeminiAssessmentService), mock (the engine's own offline MockClient),
fixture (a scripted stand-in for the whole module, used while no provider keys are present)."""
import json
import re
import threading
from datetime import datetime, timezone

from .. import config
from ..ports import EngineError, TurnResult

STOP_PHRASE = "I want to stop here."
from ..safety import CRISIS_RE as _CRISIS, QUESTIONNAIRE_RE as _Q  # noqa: E402


class _Scope:
    """Same interface as the old compiled regex: .search(text)."""
    @staticmethod
    def search(text):
        return _CRISIS.search(text or "") or _Q.search(text or "")


SCOPE_BLOCK = _Scope()

END_REASON_MAP = {"planner_finish": "completed", "patient_stop": "participant_stop", "question_budget": "question_limit",
                  "no_eligible_topics": "no_more_topics", "no_interview_direction": "no_direction",
                  "planner_attempt_budget": "engine_limit"}


DAILY_QUOTA = re.compile(r"PerDay|requests per day|per day limit|daily (?:request )?(?:quota|limit)", re.I)
DAILY_MESSAGE = ("The AI provider's daily limit for this key has been reached. Your work is saved. It resets within a day, "
                 "or a paid key removes the limit.")


def map_exception(exc: Exception) -> EngineError:
    """Engine exceptions are generic Python errors with English text; stable codes are decided here, once."""
    text = str(exc)
    name = type(exc).__name__
    if name == "AssessmentReplayMismatch":
        return EngineError("ASSESSMENT_REPLAY_MISMATCH", "The saved conversation needs to be recovered before continuing.")
    if name == "InteractiveDeadlineExceeded":
        return EngineError("ENGINE_TIMEOUT", "The model timed out.", retryable=True)
    if name == "AssessmentProviderUnavailable":
        return EngineError("PROVIDER_UNAVAILABLE", "The model is temporarily unavailable.", retryable=True)
    if name == "QuotaExhausted":
        return EngineError("PROVIDER_QUOTA", "The provider quota is exhausted.", retryable=True)
    if isinstance(exc, KeyError):
        return EngineError("SESSION_NOT_FOUND", "Unknown session.")
    if isinstance(exc, ValueError):
        if "18 or older" in text:
            return EngineError("AGE_NOT_ELIGIBLE", text)
        if "outside this fictional study" in text:
            return EngineError("OUT_OF_SCOPE_CONTENT", text)
        if "different reply was already accepted" in text:
            return EngineError("REPLY_CONFLICT", text)
        if "currently displayed question" in text:
            return EngineError("QUESTION_MISMATCH", text)
        if "live or mock mode" in text:
            return EngineError("ENGINE_MODE_MISMATCH", text)
        return EngineError("INVALID_INPUT", text)
    if DAILY_QUOTA.search(text):
        return EngineError("PROVIDER_QUOTA_DAILY", DAILY_MESSAGE, retryable=False)
    if re.search(r"quota_limited|rate[- ]?limited|\b429\b|RESOURCE_EXHAUSTED|quota exceeded", text, re.I):
        return EngineError("PROVIDER_QUOTA", "The provider's request limit was reached; retrying shortly.", retryable=True)
    if re.search(r"interactive_timeout|timed? ?out|\b50[234]\b|temporarily unavailable|UNAVAILABLE|overloaded", text, re.I):
        return EngineError("PROVIDER_UNAVAILABLE", "The model is temporarily unavailable.", retryable=True)
    if isinstance(exc, RuntimeError):
        if "busy" in text.lower():
            return EngineError("SESSION_BUSY", text, retryable=True)
        return EngineError("ENGINE_FAILED", text)
    return EngineError("ENGINE_FAILED", f"{name}: {text}")


def _turn(result: dict, reasoning: dict | None = None) -> TurnResult:
    return TurnResult(state=result["state"], text=result["text"], engine_question_ref=result.get("question_id"),
                      accepted_replies=result.get("accepted_replies", 0), end_reason=result.get("end_reason"),
                      handoff=result.get("handoff"), reasoning=reasoning)


class EngineAssessment:
    """Wraps assessment_component.gemini_profile.GeminiAssessmentService (live or the engine's mock mode).

    The engine's fast profile fails a turn instead of falling back to its stronger review model. At temperature 0 a turn that
    fails once (for example when the question-writer repeats an earlier question) fails identically on every retry. After
    FALLBACK_AFTER consecutive failures of the same session the adapter switches that session to a second service whose strict
    mode is off, which lets the engine fall back to its stronger model for the turn."""

    FALLBACK_AFTER = 1

    def __init__(self, mode: str):
        assert mode in ("live", "mock")
        self.mode = mode
        config.engine_paths()
        missing = config.missing_keys("assessment", mode)
        if missing:
            raise EngineError("MISSING_KEYS", "Missing API key(s): " + ", ".join(missing))
        from assessment_component import gemini_profile
        from assessment_component.gemini_profile import GeminiAssessmentService
        for env_name, attr in (("HAWEN_ASSESSMENT_INTERVIEW_MODEL", "INTERVIEW_MODEL"), ("HAWEN_ASSESSMENT_REVIEW_MODEL", "REVIEW_MODEL")):
            if config.env_model(env_name):                    # switch the model without touching engine files
                setattr(gemini_profile, attr, config.env_model(env_name))
        storage = config.ENGINE_STORAGE / f"assessment-{mode}"
        storage.mkdir(parents=True, exist_ok=True)
        self.service = GeminiAssessmentService(storage, mock=(mode == "mock"))
        self._relaxed = None
        self._storage = storage
        self._fails: dict[str, int] = {}
        self._lock = threading.Lock()

    def _service_for(self, ref: str):
        if self.mode == "live" and self._fails.get(ref, 0) >= self.FALLBACK_AFTER:
            with self._lock:
                if self._relaxed is None:
                    from assessment_component.gemini_profile import GeminiAssessmentService
                    self._relaxed = GeminiAssessmentService(self._storage, mock=False)
                    self._relaxed.cfg["structured_gemini"] = False       # strict fast-only mode off: the stronger model may answer
            return self._relaxed
        return self.service

    def _read_reasoning(self, ref: str, result: dict) -> dict:
        if result.get("accepted_replies", 0) == 0 and result.get("state") == "awaiting_reply":
            return {
                "stage": "opening",
                "mode": self.mode,
                "action": "ask",
                "topic": "main_concern",
                "information_goal": "Hear the patient's primary concern in their own words.",
                "reason": "Opening the adaptive clinical assessment interview.",
            }
        folder = self._storage / ref
        decisions = []
        evidence = []
        coverage = {}
        synthesis = {}
        try:
            decisions_path = folder / "planner_decisions.json"
            if decisions_path.is_file():
                decisions = json.loads(decisions_path.read_text(encoding="utf8")) or []
        except (OSError, ValueError):
            decisions = []
        try:
            evidence_path = folder / "evidence.json"
            if evidence_path.is_file():
                evidence = json.loads(evidence_path.read_text(encoding="utf8")) or []
        except (OSError, ValueError):
            evidence = []
        try:
            coverage_path = folder / "coverage.json"
            if coverage_path.is_file():
                coverage = json.loads(coverage_path.read_text(encoding="utf8")) or {}
        except (OSError, ValueError):
            coverage = {}
        last_decision = decisions[-1] if decisions else {}
        if result.get("state") == "complete":
            try:
                synthesis_path = folder / "synthesis.json"
                if synthesis_path.is_file():
                    synthesis = json.loads(synthesis_path.read_text(encoding="utf8")) or {}
            except (OSError, ValueError):
                synthesis = {}
            return {
                "stage": "closing",
                "mode": self.mode,
                "action": "finish",
                "reason": last_decision.get("reason") or synthesis.get("rationale") or "Assessment concluded.",
                "provisional_label": synthesis.get("provisional_label"),
                "rationale": synthesis.get("rationale") or "",
                "evidence_count": len(evidence),
                "missing_information": synthesis.get("missing_information") or [],
            }
        after_turn = last_decision.get("after_turn")
        new_findings = [
            {"topic": item.get("topic"), "status": item.get("status"), "quote": item.get("quote")}
            for item in evidence
            if after_turn and item.get("message_id") == after_turn
        ]
        covered_topics = sum(
            1 for entry in coverage.values()
            if isinstance(entry, dict) and entry.get("status") in ("answered", "partial", "declined", "unknown")
        )
        return {
            "stage": "follow_up",
            "mode": self.mode,
            "action": last_decision.get("action") or "ask",
            "topic": last_decision.get("topic"),
            "information_goal": last_decision.get("information_goal"),
            "reason": last_decision.get("reason") or "",
            "evidence_ids": last_decision.get("evidence_ids") or [],
            "listening_quote": last_decision.get("listening_quote"),
            "delivery": last_decision.get("delivery"),
            "after_turn": after_turn,
            "new_findings": new_findings,
            "covered_topics": covered_topics,
        }

    def _call(self, ref: str, method: str, *a, **kw) -> TurnResult:
        try:
            raw = getattr(self._service_for(ref), method)(*a, **kw)
            result = _turn(raw, reasoning=self._read_reasoning(ref, raw))
        except Exception as exc:  # noqa: BLE001 - mapped to stable codes
            err = map_exception(exc)
            if err.code in ("ENGINE_FAILED", "PROVIDER_QUOTA"):
                err = self._explain_failure(ref, err)
            if err.code == "ENGINE_TIMEOUT" and self._validation_dead_end(ref):
                self._fails[ref] = self._fails.get(ref, 0) + 1          # only this kind of failure repeats identically; plain timeouts just retry
            raise err from exc
        self._fails.pop(ref, None)
        return result

    TRANSIENT = re.compile(r"network error|timed? ?out|connection (?:reset|aborted|refused|error)|temporarily|HTTP (?:408|429|500|502|503|504)|"
                           r"rate[- ]?limit|RESOURCE_EXHAUSTED|overloaded|read operation", re.I)

    def _validation_dead_end(self, ref: str) -> bool:
        """True when the fast model's wording was rejected by the engine's own validation (retrying the same request cannot help).
        Switching models after a plain network timeout is wrong: the retry would write different wording than the first attempt."""
        try:
            status = json.loads((self._storage / ref / "status.json").read_text(encoding="utf8"))
        except (OSError, ValueError, AttributeError):
            return False
        return "did not produce a validated result" in str(status.get("error", ""))

    def _explain_failure(self, ref: str, err: EngineError) -> EngineError:
        """The engine reports 'Assessment failed' and keeps the real cause in the session's status.json. Network and provider
        errors there are transient (the engine itself says to retry the same session); anything else stays permanent."""
        try:
            status = json.loads((self._storage / ref / "status.json").read_text(encoding="utf8"))
        except (OSError, ValueError):
            return err
        raw_cause = re.sub(r"\s+", " ", str(status.get("error", "")))
        cause = raw_cause[:1500]
        if DAILY_QUOTA.search(raw_cause):
            return EngineError("PROVIDER_QUOTA_DAILY", DAILY_MESSAGE, retryable=False)
        if self.TRANSIENT.search(cause):
            return err if err.code == "PROVIDER_QUOTA" else EngineError("PROVIDER_UNAVAILABLE", "The model connection dropped; retrying.", retryable=True)
        return err if err.code == "PROVIDER_QUOTA" else EngineError("ENGINE_FAILED", f"{err.message} ({cause})" if cause else err.message)

    def start(self, name, age):
        try:
            raw = self.service.start_session(fictional_name=name, age=age)
        except Exception as exc:  # noqa: BLE001
            raise map_exception(exc) from exc
        return raw["session_id"], _turn(raw, reasoning=self._read_reasoning(raw["session_id"], raw))

    def reply(self, ref, question_ref, text):
        return self._call(ref, "submit_reply", ref, question_id=question_ref, text=text)

    def retry_displayed_reply(self, ref, question_ref, text, displayed):
        return self._call(ref, "retry_displayed_reply", ref, question_id=question_ref, text=text, displayed=displayed)

    def stop(self, ref, question_ref):
        return self.reply(ref, question_ref, STOP_PHRASE)

    def get(self, ref):
        return self._call(ref, "get_session", ref)


# ---------------------------------------------------------------- fixture (whole-module stand-in) ---

_SCRIPT = [
    ("mood", "That sounds like a lot to carry. How has this been affecting your everyday routine?"),
    ("daily_impact", "Thank you for sharing that. Have you noticed changes in your sleep or energy over the past two weeks?"),
    ("sleep", "When you wake up early, what tends to be on your mind?"),
    ("interest", "Are there things you used to enjoy that feel harder to start lately?"),
    ("timing", "When did you first notice these changes, and have they stayed the same since?"),
]
_TOPIC_NAMES = {"mood": "low mood", "daily_impact": "impact on daily routine", "sleep": "sleep and energy",
                "interest": "interest and enjoyment", "timing": "timing of the changes"}
_LABELS = {"MDD_SINGLE": "Major depressive disorder, single episode",
           "ADJUSTMENT_DEPRESSED": "Adjustment disorder with depressed mood",
           "INSUFFICIENT_INFORMATION": "Insufficient information to choose a pattern"}


class FixtureAssessment:
    """Scripted interviewer that builds a schema-valid handoff from the patient's own words.
    It substitutes for the WHOLE assessment module (not just a provider) and is labelled that way in the preflight."""

    mode = "fixture"
    _lock = threading.Lock()

    def __init__(self):
        self.dir = config.ENGINE_STORAGE / "assessment-fixture"
        self.dir.mkdir(parents=True, exist_ok=True)
        config.engine_paths()

    def _path(self, ref):
        if not re.fullmatch(r"[0-9a-f]{32}", ref or ""):
            raise EngineError("INVALID_INPUT", "Invalid session ID.")
        return self.dir / f"{ref}.json"

    def _load(self, ref):
        path = self._path(ref)
        if not path.is_file():
            raise EngineError("SESSION_NOT_FOUND", "Unknown session.")
        return json.loads(path.read_text(encoding="utf8")), path

    def _view(self, data):
        return TurnResult(state=data["state"], text=data["text"], engine_question_ref=data["qref"],
                          accepted_replies=len(data["replies"]), end_reason=data.get("end_reason"),
                          handoff=data.get("handoff"), reasoning=data.get("last_reasoning"))

    def start(self, name, age):
        import uuid
        if type(age) is not int or age < 18 or not (name or "").strip():
            raise EngineError("AGE_NOT_ELIGIBLE", "Supply a name and an age of 18 or older.")
        ref = uuid.uuid4().hex
        first = name.split()[0]
        text = f"Hi {first}, it’s nice to see you. I’m an AI assessment assistant. How have you been feeling lately?"
        opening_reasoning = {
            "stage": "opening",
            "mode": "fixture",
            "action": "ask",
            "topic": "main_concern",
            "information_goal": "Establish presenting concern",
            "reason": "Opening the structured intake conversation to explore how the patient has been feeling.",
        }
        data = {"name": name, "age": age, "replies": [], "history": [{"id": "m0001", "speaker": "interviewer", "text": text}],
                "state": "awaiting_reply", "text": text, "qref": "m0001", "last_reasoning": opening_reasoning}
        self._path(ref).write_text(json.dumps(data), encoding="utf8")
        return ref, self._view(data)

    def reply(self, ref, question_ref, text):
        from .. import faults
        faults.hit("assessment")
        with self._lock:
            data, path = self._load(ref)
            for r in data["replies"]:
                if r["qref"] == question_ref:
                    if r["text"] != text.strip():
                        raise EngineError("REPLY_CONFLICT", "A different reply was already accepted for this question.")
                    return self._view(data)
            if data["state"] != "awaiting_reply" or question_ref != data["qref"]:
                raise EngineError("QUESTION_MISMATCH", "Reply to the currently displayed question.")
            if SCOPE_BLOCK.search(text):
                raise EngineError("OUT_OF_SCOPE_CONTENT", "Input is outside this fictional study's scope.")
            text = text.strip()
            n = len(data["history"])
            patient_id = f"m{n + 1:04d}"
            data["history"].append({"id": patient_id, "speaker": "patient", "text": text})
            data["replies"].append({"qref": question_ref, "text": text, "mid": patient_id})
            from assessment_component.participation import participation_action
            stop = participation_action(text) == "stop"
            idx = len(data["replies"])
            if stop or idx >= len(_SCRIPT) + 1:
                self._complete(data, stopped=bool(stop))
            else:
                topic, question = _SCRIPT[idx - 1]
                topic_label = _TOPIC_NAMES.get(topic, topic)
                data["text"] = question
                data["qref"] = f"m{len(data['history']) + 1:04d}"
                data["history"].append({"id": data["qref"], "speaker": "interviewer", "text": question})
                data["last_reasoning"] = {
                    "stage": "follow_up",
                    "mode": "fixture",
                    "action": "ask",
                    "topic": topic,
                    "topic_label": topic_label,
                    "information_goal": f"Explore {topic_label}",
                    "reason": f"Patient shared initial details; next exploring {topic_label} to assess symptom breadth and impact.",
                    "new_findings": [{"topic": topic_label, "status": "reported_present", "quote": text[:200]}],
                }
            path.write_text(json.dumps(data), encoding="utf8")
            return self._view(data)

    def stop(self, ref, question_ref):
        return self.reply(ref, question_ref, STOP_PHRASE)

    def get(self, ref):
        data, _ = self._load(ref)
        return self._view(data)

    def _complete(self, data, stopped: bool):
        from assessment_component.handoff import VALIDATOR
        replies = [r for r in data["replies"] if r["text"] != STOP_PHRASE]
        findings = []
        for i, r in enumerate(replies):
            topic = _SCRIPT[min(i, len(_SCRIPT) - 1)][0] if i else "main_concern"
            findings.append({"finding_id": f"f{i + 1:04d}", "topic": _TOPIC_NAMES.get(topic, "main concern"),
                             "status": "reported_present", "time_reference": None, "attributes": {}, "quote": r["text"],
                             "message_id": r["mid"], "context_message_ids": [], "related_finding_id": None})
        enough = len(replies) >= 3 and not stopped
        label = "MDD_SINGLE" if enough else "INSUFFICIENT_INFORMATION"
        ids = [f["finding_id"] for f in findings]
        end = "patient_stop" if stopped else "planner_finish"
        closing = ("Of course. We can stop here." if stopped else
                   "We talked about how you have been feeling lately, including low mood, tiredness and how it touches your daily "
                   "routine. Some details are still unclear, such as how long this has lasted and what came before it. "
                   "This sounds like a pattern worth looking at more closely, and nothing is decided yet.")
        if not enough and not stopped:
            closing = "We talked about how things have been for you. Some details are still unclear, so there is not enough information yet to describe a pattern."
        none_doc = {"status": "not_documented", "statements": []}
        handoff = {
            "schema_version": "0.3.0",
            "source": {"protocol": "fixture-scripted-interview-1", "run_id": "fixture", "case_id": "fixture",
                       "interview_finished_at": datetime.now(timezone.utc).isoformat(), "stop_reason": end},
            "presenting_concerns": [{"text": f["quote"], "finding_ids": [f["finding_id"]]} for f in findings[:2]],
            "functioning_baseline": [{"text": f["quote"], "finding_ids": [f["finding_id"]]} for f in findings[1:3]],
            "evidence": findings,
            "assessment": {"review_status": "provisional_for_review", "primary_label": label,
                           "primary_label_display": _LABELS[label], "supporting_finding_ids": ids if enough else [],
                           "alternatives": ([{"label": "Adjustment disorder with depressed mood",
                                              "reason": "Stressor timing has not been established.",
                                              "finding_ids": ids[:1]}] if enough else []),
                           "interpretation_limits": ["Earlier similar periods were not discussed."] if enough else []},
            "planning_context": {k: dict(none_doc) for k in ("reason_for_seeking_help", "goals", "preferences", "barriers",
                                 "strengths_and_supports", "current_support_and_care", "previous_care_and_response", "coping_strategies")},
            "open_questions": ([{"question": "What is known about earlier similar periods?",
                                 "why_it_matters": "A single episode and a recurrent pattern lead to different plans.",
                                 "related_finding_ids": ids[:1]}] if enough else []),
            "next_step_preference": {"status": "not_discussed", "source": None},
        }
        errors = list(VALIDATOR.iter_errors(handoff))
        if errors:
            raise EngineError("HANDOFF_INVALID", errors[0].message)
        data.update(
            state="complete",
            end_reason=end,
            text=closing,
            qref=None,
            handoff=handoff,
            last_reasoning={
                "stage": "closing",
                "mode": "fixture",
                "action": "finish",
                "provisional_label": label,
                "reason": "Stopped by patient request." if stopped else (
                    "Collected sufficient symptom coverage across mood, impact, sleep, interest, and timing."
                    if enough else "Insufficient symptom coverage to form a provisional pattern."
                ),
                "evidence_count": len(findings),
            },
        )
        data["history"].append({"id": f"m{len(data['history']) + 1:04d}", "speaker": "interviewer", "text": closing})


def build(mode: str):
    return FixtureAssessment() if mode == "fixture" else EngineAssessment(mode)
