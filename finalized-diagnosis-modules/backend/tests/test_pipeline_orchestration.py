"""Drive the engine's REAL orchestrator (integration.pipeline.run_pipeline) through its branches.
Assessment runs on the engine's own offline MockClient; treatment and therapy run their real code with the model providers faked."""
import pytest
import json
import tempfile
from pathlib import Path

from conftest import H  # noqa: F401
from test_real_modules import FakeTherapist, _fake_structured

from app import config

config.engine_paths()


def scripted(replies, gate_answer):
    queue = list(replies)

    def input_fn(prompt):
        if "anyway" in prompt:
            return gate_answer
        if not queue:
            raise EOFError
        return queue.pop(0)
    return input_fn


def patch_everything(monkeypatch):
    import integration.pipeline as P
    import integration.therapy_runner as R
    import integration.treatment_runner as TR
    from assessment_component.gemini_profile import GeminiAssessmentService
    from app.adapters.treatment import _fixture_plan
    monkeypatch.setenv("GOOGLE_API_KEY", "fake")
    monkeypatch.setenv("NVIDIA_API_KEY", "fake")
    monkeypatch.setattr(P, "GeminiAssessmentService", lambda storage, mock=False: GeminiAssessmentService(storage, mock=True))
    monkeypatch.setattr(TR, "_generate_plan_gemini", lambda up, pj, gc, *, run_judge, generator_model, judge_model, header: (header + "\n\n" + _fixture_plan(
        {"demographics": {"name": "Alex", "age": 30}, "assessment_handoff": {"evidence": []}}), None, ""))
    ids: list[str] = []
    monkeypatch.setattr(R, "call_structured", _fake_structured(ids))
    monkeypatch.setattr(R, "create_therapist_runtime", lambda tools, gemma_model=None: FakeTherapist())
    monkeypatch.setattr(R, "update_rolling_summary", lambda *a, **k: "")
    return P


def test_branch_gate_declined_pauses_before_treatment(monkeypatch):
    P = patch_everything(monkeypatch)
    out = []
    run_dir, record = P.run_pipeline(name="Alex", age=30, runs_dir=Path(tempfile.mkdtemp()), input_fn=scripted(["I feel low.", "I missed a shift."], "n"),
                                     output_fn=out.append, run_judge=False)
    assert record["assessment_handoff"]["assessment"]["primary_label"] == "INSUFFICIENT_INFORMATION"
    assert record["treatment_plan"] is None and any("Clinical Gate Notice" in o for o in out)
    assert (run_dir / "01_assessment_handoff.json").is_file() and not (run_dir / "02_treatment_plan.txt").exists()


@pytest.mark.heavy
def test_branch_gate_forced_runs_all_three_modules_and_resumes(monkeypatch):
    P = patch_everything(monkeypatch)
    out = []
    runs = Path(tempfile.mkdtemp())
    therapy_replies = ["I've been putting things off.", "Yes, that sounds right.", "I felt it was my fault.", "Okay, I'll try."]
    run_dir, record = P.run_pipeline(name="Alex", age=30, runs_dir=runs, force=True, run_judge=False, output_fn=out.append,
                                     input_fn=scripted(["I feel low.", "I missed a shift."] + therapy_replies, "y"))
    # stage 1 -> 2 hand-off
    h = json.loads((run_dir / "01_assessment_handoff.json").read_text())
    assert h["schema_version"] == "0.3.0" and record["treatment_input"]["evidence"] == record["assessment_handoff"]["evidence"] and "INSUFFICIENT_INFORMATION" in record["treatment_input"]["diagnosis"]
    # stage 2 -> 3 hand-off
    assert record["treatment_plan"].startswith("Client Name: Alex") and "WEEKLY SESSION TIMELINE" in record["treatment_plan"]
    assert (run_dir / "02_guideline_context.txt").stat().st_size > 500            # real NICE retrieval ran
    # stage 3 result
    assert len(record["sessions"]) == 1 and record["sessions"][0]["turn_count"] == 4
    tsp = record["therapy_state"]["therapy_specific_parameters"]
    assert tsp["homework"][0]["task"] == "Write one thought record this week"
    assert json.loads((run_dir / "03_therapy_session_1.json").read_text())["state_patch"]["new_coping_strategies"] == ["Paced breathing"]
    assert record["assessment_handoff"] == h                                      # intake stays untouched
    # resume: therapy session 2 picks up the previous session summary and stored plan
    run_dir2, record2 = P.run_pipeline(resume_dir=run_dir, stage="therapy", run_judge=False, output_fn=out.append,
                                       input_fn=scripted(therapy_replies, "y"))
    assert len(record2["sessions"]) == 2
