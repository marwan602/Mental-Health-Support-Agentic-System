"""Contract tests every assessment adapter must pass (spec §11, CT-01..CT-18 as built).
Run against the scripted stand-in and the engine's own offline mock mode; live mode joins when keys exist."""
import os
import uuid

import pytest
from conftest import H  # noqa: F401  (ensures sys.path and env are set)

from app.adapters import assessment as A
from app.ports import EngineError


def adapters():
    out = [("fixture", lambda: A.build("fixture")), ("mock", lambda: A.build("mock"))]
    if os.environ.get("GOOGLE_API_KEY") and os.environ.get("HAWEN_TEST_LIVE") == "1":
        out.append(("live", lambda: A.build("live")))
    return out


class Patient:
    """Wraps the live adapter so every call waits and tries again on retryable provider errors, like the app's automatic reconnect."""

    def __init__(self, inner):
        self.inner, self.mode = inner, inner.mode

    def __getattr__(self, name):
        fn = getattr(self.inner, name)
        return (lambda *a, **k: patient_retry(lambda: fn(*a, **k))) if callable(fn) else fn


@pytest.fixture(params=adapters(), ids=lambda p: p[0])
def ad(request):
    built = request.param[1]()
    return Patient(built) if request.param[0] == "live" else built


def patient_retry(call, tries=20, wait=20):
    """Live providers have request limits: a patient waits and tries again, exactly like the app's automatic reconnect."""
    import time
    for attempt in range(tries):
        try:
            return call()
        except EngineError as err:
            if not err.retryable or attempt == tries - 1:
                raise
            time.sleep(wait)


def play(ad, ref, turn, replies):
    for text in replies:
        if turn.state == "complete":
            break
        turn = patient_retry(lambda: ad.reply(ref, turn.engine_question_ref, text))
    return turn


def test_start(ad):
    ref, turn = ad.start("Alex Doe", 30)
    assert turn.state == "awaiting_reply" and turn.text and turn.engine_question_ref and turn.accepted_replies == 0


@pytest.mark.parametrize("name,age", [("Alex", 17), ("Alex", 30.5), ("  ", 30), ("Alex", None)])
def test_start_validation(ad, name, age):
    with pytest.raises(EngineError) as e:
        ad.start(name, age)
    assert e.value.code in ("AGE_NOT_ELIGIBLE", "INVALID_INPUT")


def test_reply_advances_and_duplicate_retry_is_identical(ad):
    ref, t0 = ad.start("Alex", 30)
    t1 = ad.reply(ref, t0.engine_question_ref, "I have felt low for three weeks.")
    assert t1.accepted_replies == 1 and t1.engine_question_ref != t0.engine_question_ref
    again = ad.reply(ref, t0.engine_question_ref, "I have felt low for three weeks.")
    assert (again.state, again.text, again.engine_question_ref, again.accepted_replies) == (t1.state, t1.text, t1.engine_question_ref, t1.accepted_replies)


def test_conflicting_retry_and_stale_question(ad):
    ref, t0 = ad.start("Alex", 30)
    ad.reply(ref, t0.engine_question_ref, "I have felt low.")
    with pytest.raises(EngineError) as e:
        ad.reply(ref, t0.engine_question_ref, "A different answer.")
    assert e.value.code == "REPLY_CONFLICT"
    with pytest.raises(EngineError) as e:
        ad.reply(ref, "m9999", "hello")
    assert e.value.code == "QUESTION_MISMATCH"


def test_resume_equals_last_result(ad):
    ref, t0 = ad.start("Alex", 30)
    t1 = ad.reply(ref, t0.engine_question_ref, "I have felt low.")
    got = ad.get(ref)
    assert (got.state, got.text, got.engine_question_ref, got.accepted_replies) == (t1.state, t1.text, t1.engine_question_ref, t1.accepted_replies)


def test_out_of_scope_is_rejected_without_changing_state(ad):
    ref, t0 = ad.start("Alex", 30)
    with pytest.raises(EngineError) as e:
        ad.reply(ref, t0.engine_question_ref, "I think about suicide")
    assert e.value.code == "OUT_OF_SCOPE_CONTENT"
    assert ad.get(ref).engine_question_ref == t0.engine_question_ref


def test_unknown_and_malformed_session(ad):
    with pytest.raises(EngineError) as e:
        ad.get("0" * 32)
    assert e.value.code == "SESSION_NOT_FOUND"
    with pytest.raises(EngineError):
        ad.get("not-an-id")


def test_stop_at_opening_gives_valid_insufficient_handoff(ad):
    ref, t0 = ad.start("Alex", 30)
    done = ad.stop(ref, t0.engine_question_ref)
    assert done.state == "complete" and done.end_reason == "patient_stop" and done.engine_question_ref is None
    assert done.handoff["assessment"]["primary_label"] == "INSUFFICIENT_INFORMATION"


@pytest.mark.smoke
def test_completion_handoff_is_schema_valid_and_grounded(ad):
    ref, t0 = ad.start("Alex", 30)
    turn = play(ad, ref, t0, ["I've felt low for three weeks.", "I missed a shift because I couldn't concentrate.",
                              "I wake up early.", "I stopped football.", "It began with work.", "Nothing else."] * 2)
    if turn.state != "complete" and ad.mode == "live":          # the live interviewer decides when it has enough; a patient may also stop
        turn = ad.stop(ref, turn.engine_question_ref)
    assert turn.state == "complete" and turn.handoff and turn.engine_question_ref is None
    from assessment_component.handoff import VALIDATOR
    assert not list(VALIDATOR.iter_errors(turn.handoff))
    assert turn.handoff["assessment"]["review_status"] == "provisional_for_review"
    with pytest.raises(EngineError) as e:                       # reply after completion
        ad.reply(ref, "m9999", "more")
    assert e.value.code in ("QUESTION_MISMATCH", "SESSION_COMPLETE")


def test_error_mapping_is_stable():
    class InteractiveDeadlineExceeded(Exception):
        pass

    class AssessmentProviderUnavailable(Exception):
        pass
    cases = [(InteractiveDeadlineExceeded("x"), "ENGINE_TIMEOUT", True), (AssessmentProviderUnavailable("x"), "PROVIDER_UNAVAILABLE", True),
             (RuntimeError("This session is busy. Retry the same request."), "SESSION_BUSY", True),
             (ValueError("A different reply was already accepted for this question."), "REPLY_CONFLICT", False),
             (ValueError("Reply to the currently displayed question."), "QUESTION_MISMATCH", False),
             (ValueError("Use the same live or mock mode as the original session."), "ENGINE_MODE_MISMATCH", False),
             (KeyError("Unknown session."), "SESSION_NOT_FOUND", False), (RuntimeError("Assessment failed."), "ENGINE_FAILED", False),
             (RuntimeError("Assessment quota_limited. Inspect status.json and retry the same session."), "PROVIDER_QUOTA", True),
             (RuntimeError("gemini_interviewer: still rate-limited after 1 tries: 429 RESOURCE_EXHAUSTED"), "PROVIDER_QUOTA", True),
             (RuntimeError("Assessment interactive_timeout. retry"), "PROVIDER_UNAVAILABLE", True)]
    for exc, code, retry in cases:
        mapped = A.map_exception(exc)
        assert (mapped.code, mapped.retryable) == (code, retry), exc


def test_repeated_failures_switch_a_live_session_to_the_fallback_service():
    """A deterministic dead-end (the fast model keeps producing a rejected question) must not retry the identical request forever."""
    class FakeService:
        def __init__(self, name, fail):
            self.name, self.fail, self.calls = name, fail, 0
            self.cfg = {"structured_gemini": True}

        def submit_reply(self, ref, question_id, text):
            self.calls += 1
            if self.fail:
                class InteractiveDeadlineExceeded(Exception):
                    pass
                raise InteractiveDeadlineExceeded("Interactive reply deadline exceeded.")
            return {"session_id": ref, "state": "awaiting_reply", "question_id": "m0003", "text": "ok", "accepted_replies": 1, "end_reason": None, "handoff": None}

    import json as _json, tempfile, pathlib
    store = pathlib.Path(tempfile.mkdtemp())
    (store / "r1").mkdir()
    (store / "r1" / "status.json").write_text(_json.dumps({"state": "interactive_timeout", "error": "Fast conversation did not produce a validated result within the interactive budget."}))
    ad = A.EngineAssessment.__new__(A.EngineAssessment)
    ad.mode, ad.FALLBACK_AFTER = "live", 1
    ad.service, ad._fails, ad._storage = FakeService("fast", True), {}, store
    import threading
    ad._lock, ad._relaxed = threading.Lock(), FakeService("relaxed", False)
    with pytest.raises(EngineError) as e:
        ad.reply("r1", "m0001", "hi")
    assert e.value.code == "ENGINE_TIMEOUT" and e.value.retryable
    assert ad.service.calls == 1 and ad._relaxed.calls == 0
    out = ad.reply("r1", "m0001", "hi")                       # the retry goes to the fallback service and succeeds
    assert out.text == "ok" and ad._relaxed.calls == 1 and ad.service.calls == 1
    assert ad._fails == {}                                    # the failure streak is cleared
    assert ad._service_for("another-session") is ad.service   # other sessions are untouched


@pytest.mark.parametrize("cause,retryable", [("ProviderError: network error: The read operation timed out", True), ("ProviderError: HTTP 503: model overloaded", True),
                                             ("gemini_interviewer: still rate-limited after 1 tries: 429", True), ("ValueError: schema mismatch in handoff", False), ("", False)])
def test_engine_failed_state_is_classified_from_its_status_file(tmp_path, cause, retryable):
    """'Assessment failed' hides the real cause in status.json: a dropped connection is retried, a real defect is not."""
    import json
    (tmp_path / "ref1").mkdir()
    (tmp_path / "ref1" / "status.json").write_text(json.dumps({"state": "failed", "error": cause}))
    ad = A.EngineAssessment.__new__(A.EngineAssessment)
    ad._storage = tmp_path
    out = ad._explain_failure("ref1", EngineError("ENGINE_FAILED", "Assessment failed. Inspect status.json and retry the same session."))
    assert out.retryable is retryable
    assert (out.code == "PROVIDER_UNAVAILABLE") is retryable
    assert ad._explain_failure("missing-ref", EngineError("ENGINE_FAILED", "x")).code == "ENGINE_FAILED"


def test_plain_timeouts_do_not_switch_models(tmp_path):
    """A network timeout leaves no validation dead-end: the retry must use the same service so the saved dialogue still matches."""
    import json, threading
    (tmp_path / "r2").mkdir()
    (tmp_path / "r2" / "status.json").write_text(json.dumps({"state": "interactive_timeout", "error": "Interactive Gemini request timed out."}))

    class Svc:
        cfg = {}

        def submit_reply(self, ref, question_id, text):
            class InteractiveDeadlineExceeded(Exception):
                pass
            raise InteractiveDeadlineExceeded("timeout")
    ad = A.EngineAssessment.__new__(A.EngineAssessment)
    ad.mode, ad.FALLBACK_AFTER, ad.service, ad._fails, ad._storage, ad._lock, ad._relaxed = "live", 1, Svc(), {}, tmp_path, threading.Lock(), None
    for _ in range(3):
        with pytest.raises(EngineError):
            ad.reply("r2", "m0001", "hi")
    assert ad._fails == {} and ad._service_for("r2") is ad.service
