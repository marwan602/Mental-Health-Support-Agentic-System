"""Exercise the REAL treatment and therapy module code with only the model providers faked.
These are provider-level fixtures: the engine's own orchestration, retrieval, prompts, schemas and state merging all run."""
import typing
from pathlib import Path

import pytest
from conftest import H  # noqa: F401

from app import config, plan_text
from app.adapters import therapy as T
from app.adapters import treatment as TR

config.engine_paths()
SAMPLE_HANDOFF = None


def record(with_plan_text: str | None = None):
    from integration.patient_record import build_treatment_input, create_record
    from assessment_component.handoff import VALIDATOR  # noqa: F401
    rec = create_record(name="Barry Allen", age=30)
    rec["assessment_handoff"] = __import__("json").loads(
        (config.ENGINE_ROOT / "Assessment_Diagnosis_Integration" / "examples" / "assessment_handoff.mock.json").read_text())
    rec["assessment_handoff"]["assessment"].update(primary_label="MDD_SINGLE", primary_label_display="Major depressive disorder, single episode")
    rec["treatment_input"] = build_treatment_input(rec)
    if with_plan_text:
        rec["treatment_plan"] = with_plan_text
    return rec


def test_parser_handles_a_real_generated_plan():
    raw = (Path(__file__).parent / "fixtures" / "real_plan.txt").read_text()
    parsed = plan_text.parse(raw)
    assert len(parsed["weeks"]) == 12 and parsed["weeks"][0]["homework"].startswith("Begin daily mood monitoring")
    assert len(parsed["objectives"]) == 5 and all(o["interventions"] for o in parsed["objectives"])
    assert parsed["goal"] and parsed["problem"] and parsed["safety"] and "[G" not in plan_text.patient_text("Do this [G2].")
    patient = plan_text.patient_view(parsed)
    flat = str(patient)
    assert "PHQ" not in flat and "F32" not in flat and "[G" not in flat


@pytest.mark.heavy
def test_treatment_real_retrieval_and_prompt_with_provider_faked(monkeypatch):
    """Module 2 hand-off: assessment handoff -> build_treatment_input -> real NICE PDF retrieval -> prompt -> (fake model) -> plan."""
    import integration.treatment_runner as tr
    monkeypatch.setenv("GOOGLE_API_KEY", "fake-key-for-test")
    seen = {}

    def fake_gemini(user_prompt, patient_json, guideline_context, *, run_judge, generator_model, judge_model, header):
        seen.update(prompt=user_prompt, context=guideline_context, run_judge=run_judge, patient=patient_json)
        return header + "\n\n" + TR._fixture_plan(record()), None, ""

    monkeypatch.setattr(tr, "_generate_plan_gemini", fake_gemini)
    ad = TR.EngineTreatment()
    result = ad.generate(record())
    assert seen["run_judge"] is False                                   # the judge is not part of the system
    assert len(seen["context"]) > 500 and "[G1]" in seen["context"]    # real guideline passages with citation tags
    assert "Barry Allen" in seen["patient"] and "I've felt low" in seen["patient"]   # the assessment evidence reached the generator
    assert result.mode == "live" and plan_text.parse(result.raw_text)["weeks"]
    assert result.raw_text.startswith("Client Name: Barry Allen")


class FakeTherapist:
    def invoke(self, payload):
        return {"messages": [type("M", (), {"content": "That makes sense. Tell me a little more about that moment."})()]}


def _fake_structured(plan_objective_ids):
    from integration import therapy_runner as R
    state = {"turn": 0}

    def fake(role, schema, system_prompt, user_prompt, validator=None, fallback=None, retries=3, **kw):
        if role == "planner":
            iv = typing.get_args(schema.model_fields["session_objectives"].annotation.__args__[0].model_fields["intervention"].annotation)
            cid = next(i for i in iv if i != "NONE")
            plan_objective_ids.append(cid)
            return schema(session_goal="Practise noticing one unhelpful thought.",
                          patient_summary="Notice one thought with kindness",
                          patient_quote="Small steps can change your day",
                          session_objectives=[
                {"phase": "CHECK_IN", "title": "Check in", "task": "Hear how the week went.", "intervention": "NONE"},
                {"phase": "EXPLAIN_AGENDA", "title": "Agree focus", "task": "Agree the focus.", "intervention": "NONE"},
                {"phase": "WORK", "title": "Notice a thought", "task": "Work through one example.", "intervention": cid},
                {"phase": "CLOSING", "title": "Close", "task": "Agree a practice.", "intervention": "NONE"}])
        if role == "delivery":
            return R.DeliveryGuide(guidelines=["Ask for one recent example.", "Name the thought.", "Look at the evidence."])
        if role == "reasoning":
            state["turn"] += 1
            ctl = {1: "CONTINUE", 2: "CONTINUE", 3: "WRAP_UP", 4: "END_SESSION"}.get(state["turn"], "END_SESSION")
            return R.TherapyDecision(next_action="Follow up warmly on what was shared.", intervention_id=plan_objective_ids[0] if state["turn"] == 2 else None,
                                     session_control=ctl)
        if role == "state_updater":
            return R.StatePatch(homework_updates=[R.HomeworkUpdate(task="Write one thought record this week", status="assigned")],
                                new_coping_strategies=["Paced breathing"], next_session_topics=["How the thought record went"],
                                therapy_updates=[R.TherapyItemUpdate(therapy="CBT", category="automatic_thoughts", text="Saying no makes me look lazy", status="identified")])
        raise AssertionError(f"unexpected role {role}")
    return fake


def test_therapy_real_orchestration_with_providers_faked(monkeypatch):
    """Module 3 hand-off: patient record (handoff + plan) -> real TherapySession planning, retrieval and state merge."""
    from integration import therapy_runner as R
    monkeypatch.setenv("GOOGLE_API_KEY", "fake")
    monkeypatch.setenv("NVIDIA_API_KEY", "fake")
    ids: list[str] = []
    monkeypatch.setattr(R, "call_structured", _fake_structured(ids))
    monkeypatch.setattr(R, "create_therapist_runtime", lambda tools, gemma_model=None: FakeTherapist())
    monkeypatch.setattr(R, "update_rolling_summary", lambda *a, **k: "")
    ad = T.EngineTherapy()
    rec = record(TR._fixture_plan(record()))
    before = __import__("json").dumps(rec["assessment_handoff"], sort_keys=True)

    started = ad.start(rec, "", 1, None)
    assert started.greeting and started.agenda["goal"] and [o["phase"] for o in started.agenda["objectives"]] == ["CHECK_IN", "EXPLAIN_AGENDA", "WORK", "CLOSING"]
    assert started.agenda["patient_summary"] == "Notice one thought with kindness"
    assert started.agenda["patient_quote"] == "Small steps can change your day"
    assert ad.alive(started.ref)
    phases, state = [], None
    for text in ["I've been putting things off.", "Yes, that sounds right.", "I felt it was my fault.", "Okay, I'll try."]:
        turn = ad.reply(started.ref, text, [])
        phases.append(turn.phase)
        state = turn.state
        if state == "complete":
            break
    assert state == "complete" and "practice" in phases and phases[-1] == "wrap_up"
    done = ad.finish(started.ref, rec, [], 1)
    assert done.homework == ["Write one thought record this week"]
    tsp = done.therapy_state["therapy_specific_parameters"]
    assert tsp["homework"][0]["status"] == "assigned" and tsp["CBT"]["automatic_thoughts"][0]["thought"].startswith("Saying no")
    assert "Paced breathing" in done.therapy_state["coping_strategies"]
    assert __import__("json").dumps(rec["assessment_handoff"], sort_keys=True) == before        # intake data is never edited
    assert not ad.alive(started.ref)


def test_gate_matches_the_engine_and_covers_branches():
    from app import core
    from integration.pipeline import check_clinical_gate
    base = record()["assessment_handoff"]
    cases = {"ok": ("MDD_SINGLE", "planner_finish", "not_discussed"), "stopped": ("MDD_SINGLE", "patient_stop", "not_discussed"),
             "no_disorder": ("NO_DISORDER", "planner_finish", "not_discussed"), "insufficient": ("INSUFFICIENT_INFORMATION", "planner_finish", "not_discussed"),
             "declined": ("MDD_SINGLE", "planner_finish", "declined")}
    results = {}
    for name, (label, stop, pref) in cases.items():
        h = __import__("copy").deepcopy(base)
        h["assessment"]["primary_label"], h["source"]["stop_reason"], h["next_step_preference"]["status"] = label, stop, pref
        assert core.clinical_gate(h) == check_clinical_gate(h)
        results[name] = bool(core.clinical_gate(h))
    assert results == {"ok": False, "stopped": True, "no_disorder": True, "insufficient": True, "declined": True}


def test_fixture_therapy_adapter_is_stateless_and_resumable():
    ad = T.FixtureTherapy()
    rec = record(TR._fixture_plan(record()))
    s = ad.start(rec, "", 1, {"focus": "Cognitive Restructuring", "summary": "x", "homework": "Do a thought record"})
    meta = {"focus": "Cognitive Restructuring", "homework": "Do a thought record"}
    history = [{"speaker": "therapist", "text": s.greeting, "meta": meta}]
    outs = []
    for i in range(6):
        history.append({"speaker": "patient", "text": f"reply {i}", "meta": {}})
        t = ad.reply(s.ref, f"reply {i}", history)
        history.append({"speaker": "therapist", "text": t.text, "meta": {}})
        outs.append((t.phase, t.state))
        if t.state == "complete":
            break
    assert outs[-1] == ("wrap_up", "complete") and any(p == "practice" for p, _ in outs)
    fin = ad.finish(s.ref, rec, history, 1)
    assert fin.homework == ["Do a thought record"]


def test_patient_view_strips_clinician_only_notes_from_a_live_style_plan():
    live = Path("/tmp/live_plan.txt")
    raw = live.read_text() if live.exists() else (Path(__file__).parent / "fixtures" / "real_plan.txt").read_text()
    patient = plan_text.patient_view(plan_text.parse(raw))
    flat = str(patient)
    for bad in ("Rationale:", "*Note", "[G", "PHQ", "MDD_SINGLE", "F32"):
        assert bad not in flat, bad
    assert all(o["interventions"] for o in patient["objectives"])


@pytest.mark.parametrize("variant", [
    "- **Week 1 (Session 1):** Intro – Meet and plan. **Homework:** Mood diary. Evidence: [G1].",
    "* Week 1 (Session 1): Intro - Meet and plan. homework: Mood diary. Evidence: [G1]",
    "- Week 1 (Session 1) : Intro — Meet and plan. Homework: Mood diary.",
])
def test_parser_tolerates_formatting_drift_in_the_weekly_timeline(variant):
    raw = "Problem 1: x\n\nGoal: y\n\n### WEEKLY SESSION TIMELINE\n" + variant + "\n\n### EVIDENCE REFERENCES\n[G1] z"
    weeks = plan_text.parse(raw)["weeks"]
    assert len(weeks) == 1 and weeks[0]["week"] == 1 and "Mood diary" in weeks[0]["homework"]


def test_providers_and_models_can_be_switched_from_the_environment(monkeypatch):
    """Changing API vendor or model is configuration, not code: treatment backend and model, therapy models, assessment models."""
    import integration.treatment_runner as tr
    import integration.therapy_runner as R
    from app import config as cfg
    from app.adapters import treatment as TRA
    monkeypatch.setenv("GOOGLE_API_KEY", "fake"); monkeypatch.setenv("NVIDIA_API_KEY", "fake")
    # treatment: backend + model
    seen = {}
    monkeypatch.setattr(tr, "generate_treatment_plan", lambda data, **kw: seen.update(kw) or {"treatment_plan": "Client Name: x\n- Week 1 (Session 1): A - b. Homework: c."})
    monkeypatch.setattr(cfg, "TREATMENT_BACKEND", "nvidia"); monkeypatch.setenv("HAWEN_TREATMENT_MODEL", "some/other-model")
    TRA.EngineTreatment().generate(record())
    assert seen["backend"] == "nvidia" and seen["generator_model"] == "some/other-model" and seen["run_judge"] is False
    assert cfg.missing_keys("treatment", "live") == []                                                   # NVIDIA key present
    monkeypatch.delenv("NVIDIA_API_KEY"); assert cfg.missing_keys("treatment", "live") == ["NVIDIA_API_KEY"]   # and the right key is demanded
    monkeypatch.setattr(cfg, "TREATMENT_BACKEND", "gemini"); assert cfg.missing_keys("treatment", "live") == []
    # therapy: both models
    monkeypatch.setenv("NVIDIA_API_KEY", "fake")
    got = {}

    class FakeSession:
        def __init__(self, record, **kw):
            got.update(kw)

        def start(self):
            return {"text": "hi", "session_plan": {"session_goal": "g", "session_objectives": []}}
    monkeypatch.setattr(R, "TherapySession", FakeSession)
    monkeypatch.setenv("HAWEN_THERAPY_NVIDIA_MODEL", "nv/model-x"); monkeypatch.setenv("HAWEN_THERAPY_GEMMA_MODEL", "gemma-z")
    T.EngineTherapy().start(record(), "", 1, None)
    assert got["nvidia_model"] == "nv/model-x" and got["gemma_model"] == "gemma-z"
    # assessment: interview and review model names reach the engine's configuration
    monkeypatch.setenv("HAWEN_ASSESSMENT_INTERVIEW_MODEL", "gemini-fast-x"); monkeypatch.setenv("HAWEN_ASSESSMENT_REVIEW_MODEL", "gemini-review-y")
    from app.adapters import assessment as AA
    from assessment_component import gemini_profile
    keep = (gemini_profile.INTERVIEW_MODEL, gemini_profile.REVIEW_MODEL)
    try:
        ad = AA.EngineAssessment("mock")
        assert ad.service.cfg["fast_interviewer"]["model_id"] == "gemini-fast-x" and ad.service.model["model_id"] == "gemini-review-y"
    finally:
        gemini_profile.INTERVIEW_MODEL, gemini_profile.REVIEW_MODEL = keep
