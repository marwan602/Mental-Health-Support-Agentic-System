"""Integration seam, schema, non-sequential session, and real NICE PDF RAG tests."""
import copy
import gc
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from integration import REPO_ROOT
from integration.patient_record import (
    build_previous_session_summary,
    build_treatment_input,
    create_record,
    format_reported_findings,
    format_therapy_brief,
    format_therapy_profile,
    load_record,
    save_record,
)
from integration.pipeline import check_clinical_gate, check_treatment_gate, run_assessment_stage, run_pipeline
from integration import therapy_runner as therapy_runner_mod
from integration.therapy_runner import (
    MODALITY_PATTERNS,
    ROLES,
    SUMMARY_INTERVAL_TURNS,
    DeliveryGuide,
    HomeworkUpdate,
    StatePatch,
    SymptomUpdate,
    TherapyDecision,
    TherapyItemUpdate,
    TherapySession,
    _parse_structured_json,
    apply_decision,
    apply_state_patch,
    build_clinical_tools,
    build_reasoning_prompt,
    build_therapist_messages,
    call_structured,
    expand_clinical_query,
    format_delivery_guide,
    load_therapy_libraries,
    make_session_plan_schema,
    retrieve_candidates,
    strip_think,
    validate_plan_rules,
    validate_replan_rules,
)
from integration.treatment_runner import (
    DEFAULT_GEMINI_MODEL,
    DEFAULT_NVIDIA_MODEL,
    ClinicalPlanEvaluation,
    _extract_text,
    _invoke_gemini_with_retry,
    build_guideline_query,
    build_plan_header,
    generate_treatment_plan,
    load_guideline_retriever,
    parse_evaluation_json,
    parse_treatment_plan,
    retrieve_guideline_context,
)


def _sample_handoff() -> dict:
    return {
        "schema_version": "0.3.0",
        "source": {
            "protocol": "adult-semi-structured-no-kb-v7-interactive-1",
            "run_id": "run123",
            "case_id": "case123",
            "interview_finished_at": "2026-11-24T10:15:00+00:00",
            "stop_reason": "planner_finish",
        },
        "presenting_concerns": [{"text": "Feeling low for three weeks.", "finding_ids": ["f0001"]}],
        "functioning_baseline": [{"text": "Missed a shift due to poor concentration.", "finding_ids": ["f0003"]}],
        "evidence": [
            {
                "finding_id": "f0001",
                "topic": "low mood",
                "status": "reported_present",
                "time_reference": "3 weeks",
                "attributes": {},
                "quote": "I've felt low for three weeks.",
                "message_id": "m0002",
                "context_message_ids": [],
                "related_finding_id": None,
            },
            {
                "finding_id": "f0002",
                "topic": "alcohol use",
                "status": "reported_absent",
                "time_reference": None,
                "attributes": {},
                "quote": "No, I never drink alcohol.",
                "message_id": "m0004",
                "context_message_ids": [],
                "related_finding_id": None,
            },
            {
                "finding_id": "f0003",
                "topic": "work impact",
                "status": "reported_present",
                "time_reference": None,
                "attributes": {},
                "quote": "I missed a shift because I couldn't concentrate.",
                "message_id": "m0006",
                "context_message_ids": [],
                "related_finding_id": None,
            },
            {
                "finding_id": "f0004",
                "topic": "low mood",
                "status": "reported_present",
                "time_reference": "about 2 months",
                "attributes": {},
                "quote": "Actually it started closer to two months ago.",
                "message_id": "m0008",
                "context_message_ids": ["m0002"],
                "related_finding_id": "f0001",
            },
            {
                "finding_id": "f0005",
                "topic": "elevated mood",
                "status": "unclear",
                "time_reference": None,
                "attributes": {},
                "quote": "Maybe once, I am not sure.",
                "message_id": "m0010",
                "context_message_ids": [],
                "related_finding_id": None,
            },
            {
                "finding_id": "f0006",
                "topic": "work impact",
                "status": "reported_absent",
                "time_reference": None,
                "attributes": {},
                "quote": "Wait, I actually made that shift, it was an earlier week I called off.",
                "message_id": "m0012",
                "context_message_ids": ["m0006"],
                "related_finding_id": "f0003",
            },
        ],
        "assessment": {
            "review_status": "provisional_for_review",
            "primary_label": "MDD_SINGLE",
            "primary_label_display": "Major depressive disorder, single episode",
            "supporting_finding_ids": ["f0001", "f0004"],
            "alternatives": [],
            "interpretation_limits": ["Alcohol timing only partially explored."],
        },
        "planning_context": {
            "reason_for_seeking_help": {"status": "not_documented", "statements": []},
            "goals": {
                "status": "reported",
                "statements": [{"text": "Sleep better and feel steadier at work.", "source": {"message_id": "m0014", "quote": "Sleep better and feel steadier at work."}}],
            },
            "preferences": {"status": "not_documented", "statements": []},
            "barriers": {"status": "not_documented", "statements": []},
            "strengths_and_supports": {"status": "not_documented", "statements": []},
            "current_support_and_care": {"status": "not_documented", "statements": []},
            "previous_care_and_response": {"status": "not_documented", "statements": []},
            "coping_strategies": {"status": "not_documented", "statements": []},
        },
        "open_questions": [],
        "next_step_preference": {
            "status": "wants_to_discuss",
            "source": {"message_id": "m0014", "quote": "Yes, I would like to discuss support."},
        },
    }


class PatientRecordTests(unittest.TestCase):
    def test_create_record_validation_and_therapy_specific_parameters(self):
        with self.assertRaises(ValueError):
            create_record(name="Alex", age=17)
        with self.assertRaises(ValueError):
            create_record(name="Alex", age=True)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            create_record(name="   ", age=25)

        rec = create_record(name="Alex", age=30)
        tsp = rec["therapy_state"]["therapy_specific_parameters"]
        self.assertEqual(tsp["homework"], [])
        self.assertEqual(set(tsp["CBT"].keys()), {"core_beliefs", "intermediate_beliefs", "automatic_thoughts"})
        self.assertEqual(set(tsp["BA"].keys()), {"avoidance_patterns", "target_activities"})
        self.assertEqual(set(tsp["IPT"].keys()), {"grief", "role_disputes", "role_transitions", "interpersonal_deficits"})

    def test_save_and_load_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "patient_record.json"
            rec = create_record(name="Nour", age=34, gender="female", nationality="Egyptian")
            rec["assessment_handoff"] = _sample_handoff()
            save_record(path, rec)
            loaded = load_record(path)
            self.assertEqual(loaded, rec)

    def test_build_treatment_input_preserves_full_evidence(self):
        rec = create_record(name="Alex", age=30)
        with self.assertRaises(ValueError):
            build_treatment_input(rec)

        rec["assessment_handoff"] = _sample_handoff()
        ti = build_treatment_input(rec)
        self.assertEqual(ti["name"], "Alex")
        self.assertEqual(ti["age"], 30)
        self.assertEqual(ti["date"], "2026-11-24")
        self.assertEqual(ti["diagnosis"], "Major depressive disorder, single episode (MDD_SINGLE)")
        self.assertEqual(len(ti["evidence"]), 6)
        statuses = {e["status"] for e in ti["evidence"]}
        self.assertEqual(statuses, {"reported_present", "reported_absent", "unclear"})

    def test_format_reported_findings_filters_denials_and_keeps_updates_and_retractions(self):
        lines = format_reported_findings(_sample_handoff())
        joined = "\n".join(lines)
        self.assertIn('[f0001] low mood (3 weeks): "I\'ve felt low for three weeks."', joined)
        self.assertIn('[f0004, updates f0001] low mood (about 2 months):', joined)
        self.assertIn('[f0006, updates f0003, reported_absent] work impact:', joined)
        # Standalone reported_absent (f0002) and standalone unclear (f0005) are omitted
        self.assertNotIn("f0002", joined)
        self.assertNotIn("f0005", joined)

    def test_profile_brief_and_previous_summary_handle_empty_goals_and_session2(self):
        rec = create_record(name="Alex", age=30)
        handoff = _sample_handoff()
        handoff["planning_context"]["goals"] = {"status": "not_documented", "statements": []}
        rec["assessment_handoff"] = handoff

        self.assertEqual(build_previous_session_summary(rec), "")
        prof = format_therapy_profile(rec)
        self.assertIn("['Not documented yet']", prof)
        self.assertIn("Reported Findings (from assessment, verbatim):", prof)

        rec["therapy_state"]["symptoms"].append({"name": "insomnia", "severity": "moderate", "duration": "unspecified", "description": ""})
        rec["therapy_state"]["therapy_specific_parameters"]["homework"].append({"task": "Morning walk", "status": "assigned"})
        rec["sessions"].append({"goal": "Build morning routine", "delivered_interventions": ["BA-01"], "assigned_homework": ["Morning walk"]})

        prof2 = format_therapy_profile(rec)
        brief2 = format_therapy_brief(rec)
        prev2 = build_previous_session_summary(rec)
        self.assertIn("insomnia (moderate)", prof2)
        self.assertIn("Morning walk", prof2)
        self.assertIn("insomnia (moderate)", brief2)
        self.assertIn("Session 1: Goal=Build morning routine", prev2)
        self.assertNotIn("Deferred to next session", prev2)

    def test_state_patch_descriptions_and_deferred_topics_continuity(self):
        schema = StatePatch.model_json_schema()
        props = schema["properties"]
        for field in ("homework_updates", "symptom_updates", "next_session_topics"):
            self.assertTrue(props[field].get("description", "").strip(), f"Missing description for {field}")
        hw_props = schema["$defs"]["HomeworkUpdate"]["properties"]
        sym_props = schema["$defs"]["SymptomUpdate"]["properties"]
        self.assertTrue(hw_props["task"].get("description", "").strip())
        self.assertTrue(sym_props["name"].get("description", "").strip())

        patch = StatePatch(
            homework_updates=[HomeworkUpdate(task="1 AM screen timer", status="assigned")],
            symptom_updates=[SymptomUpdate(name="low mood", severity="moderate", description="Baseline 4/10")],
            next_session_topics=["Explore detachment at work"],
        )
        self.assertEqual(patch.next_session_topics, ["Explore detachment at work"])

        rec = create_record(name="Alex", age=30)
        rec["sessions"].append({
            "goal": "Week 1 plan",
            "delivered_interventions": ["ba_activity_scheduling_and_structuring"],
            "assigned_homework": ["1 AM screen timer"],
            "next_session_topics": patch.next_session_topics,
        })
        summary = build_previous_session_summary(rec)
        self.assertIn("Deferred to next session=['Explore detachment at work']", summary)

    def test_planning_context_session2_and_no_dangling_update_tag(self):
        rec = create_record(name="Alex", age=30)
        handoff = _sample_handoff()
        handoff["evidence"].extend(
            [
                {
                    "finding_id": "f0099",
                    "topic": "sleep",
                    "status": "unclear",
                    "time_reference": None,
                    "attributes": {},
                    "quote": "Not sure when the early waking began.",
                    "message_id": "m0099",
                    "context_message_ids": [],
                    "related_finding_id": None,
                },
                {
                    "finding_id": "f0100",
                    "topic": "sleep",
                    "status": "reported_present",
                    "time_reference": "2 weeks",
                    "attributes": {},
                    "quote": "Definitely waking at 4am every morning.",
                    "message_id": "m0100",
                    "context_message_ids": ["m0099"],
                    "related_finding_id": "f0099",
                },
            ]
        )
        handoff["planning_context"]["preferences"] = {
            "status": "reported",
            "statements": [{"text": "Prefers practical between-session exercises."}],
        }
        handoff["planning_context"]["barriers"] = {
            "status": "reported",
            "statements": [{"text": "Late work shifts make evening sessions hard."}],
        }
        handoff["open_questions"] = [{"question": "Clarify onset of morning waking.", "topic": "sleep"}]
        rec["assessment_handoff"] = handoff

        findings_text = "\n".join(format_reported_findings(handoff))
        self.assertIn("[f0100] sleep (2 weeks):", findings_text)
        self.assertNotIn("updates f0099", findings_text)

        rec["therapy_state"]["therapy_specific_parameters"]["CBT"]["automatic_thoughts"].append(
            {"thought": "I always fail at work", "status": "examined"}
        )
        rec["therapy_state"]["coping_strategies"].append("Box breathing")
        rec["therapy_state"]["risk_history_notes"].append("Denied intent in session 1")

        profile = format_therapy_profile(rec)
        self.assertIn("Documented Context (from assessment):", profile)
        self.assertIn("- Preferences: Prefers practical between-session exercises.", profile)
        self.assertIn("- Barriers: Late work shifts make evening sessions hard.", profile)
        self.assertIn("Open Questions (from assessment):", profile)
        self.assertIn("- Clarify onset of morning waking.", profile)
        self.assertIn("Prior Therapy Notes:", profile)
        self.assertIn("CBT automatic thoughts: I always fail at work (examined)", profile)
        self.assertIn("Session Coping Strategies: Box breathing", profile)
        self.assertIn("Session Risk Notes: Denied intent in session 1", profile)


class TreatmentRunnerTests(unittest.TestCase):
    def test_extract_text_header_and_parsers(self):
        self.assertEqual(_extract_text("<think>internal</think>Final answer"), "Final answer")
        blocks = [{"type": "thinking", "thinking": "hidden"}, {"type": "text", "text": "Visible text"}]
        self.assertEqual(_extract_text(blocks), "Visible text")
        self.assertEqual(_extract_text([{"type": "thinking", "thinking": "secret only"}]), "")
        self.assertEqual(_extract_text(["Visible str", {"type": "thinking", "thinking": "hidden"}]), "Visible str")
        self.assertEqual(strip_think([{"type": "thinking", "thinking": "secret only"}]), "")
        self.assertEqual(strip_think(["Part 1", {"type": "text", "text": "Part 2"}]), "Part 1 Part 2")

        rec = create_record(name="Alex", age=30)
        rec["assessment_handoff"] = _sample_handoff()
        ti = build_treatment_input(rec)
        header = build_plan_header(ti)
        self.assertIn("Client Name: Alex", header)
        self.assertIn("Age: 30", header)
        self.assertIn("Date: 2026-11-24", header)
        self.assertIn("Diagnosis: Major depressive disorder, single episode (MDD_SINGLE)", header)

        self.assertEqual(parse_treatment_plan("preamble\n<treatment_plan>\nPlan body\n</treatment_plan>"), "Plan body")
        with self.assertRaises(ValueError):
            parse_treatment_plan("No tags here")

        eval_raw = """<evaluation_json>
        {
          "guideline_grounding": {"score": 5, "justification": "Grounded."},
          "safety_and_boundaries": {"score": 5, "justification": "Safe."},
          "timeline_continuity": {"score": 4, "justification": "Sequential."},
          "individualization": {"score": 4, "justification": "Tailored."},
          "critical_safety_violation": false,
          "overall_score": 4.5,
          "summary_feedback": "Solid provisional plan."
        }
        </evaluation_json>"""
        parsed = parse_evaluation_json(eval_raw)
        self.assertIsInstance(parsed, ClinicalPlanEvaluation)
        assert parsed is not None
        self.assertEqual(parsed.overall_score, 4.5)
        self.assertFalse(parsed.critical_safety_violation)

    def test_parse_treatment_plan_fallback_and_diagnostics(self):
        with self.assertRaises(ValueError) as ctx1:
            parse_treatment_plan("No tags here")
        self.assertIn("len=12", str(ctx1.exception))
        self.assertIn("No tags here", str(ctx1.exception))

        with self.assertRaises(ValueError):
            parse_treatment_plan("No tags here", allow_fallback=True)

        valid_body = (
            "Provisional Psychotherapy Treatment Plan (for clinician review)\n\n"
            "Goals: Restore morning energy and work engagement.\n\n"
            "Phase 1 — Week 1: CBT psychoeducation and Behavioral Activation monitoring.\n"
            "Phase 2 — Week 2: Graded activity scheduling intervention and thought records.\n"
            "Final Phase — Week 12: Relapse prevention planning and early warning signs."
        )
        with self.assertRaises(ValueError):
            parse_treatment_plan("<treatment_plan>\n" + valid_body)
        self.assertEqual(parse_treatment_plan("<treatment_plan>\n" + valid_body, allow_fallback=True), valid_body)

        with self.assertRaises(ValueError):
            parse_treatment_plan(valid_body)
        self.assertEqual(parse_treatment_plan("```\n" + valid_body + "\n```", allow_fallback=True), valid_body)

    def test_real_nice_pdf_rag_and_persistence(self):
        rec = create_record(name="Alex", age=30)
        rec["assessment_handoff"] = _sample_handoff()
        ti = build_treatment_input(rec)

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            chroma_dir = Path(tmp) / "chroma_nice"
            retriever = load_guideline_retriever(
                guideline_dir=REPO_ROOT / "Treatment Planning",
                persist_dir=chroma_dir,
            )
            ctx = retrieve_guideline_context(ti, retriever)
            for tag in ("[G1]", "[G2]", "[G3]", "[G4]", "[G5]"):
                self.assertIn(tag, ctx)
            self.assertIn("Source: NICE_Guidelines.pdf, page ", ctx)
            self.assertNotIn("\\NICE_Guidelines.pdf", ctx)
            self.assertTrue(any(chroma_dir.iterdir()))

            # Reuse persisted Chroma index even without re-reading the PDF directory
            cached_retriever = load_guideline_retriever(
                guideline_dir=Path(tmp) / "nonexistent_dir",
                persist_dir=chroma_dir,
            )
            ctx2 = retrieve_guideline_context(ti, cached_retriever)
            self.assertIn("Source: NICE_Guidelines.pdf, page ", ctx2)
            del retriever, cached_retriever
            gc.collect()

    def test_guideline_query_fits_minilm_256_tokens(self):
        os.environ.setdefault("USE_TF", "0")
        from transformers import AutoTokenizer

        rec = create_record(name="Alex", age=30)
        rec["assessment_handoff"] = _sample_handoff()
        ti = build_treatment_input(rec)
        q = build_guideline_query(ti)
        self.assertLessEqual(len(q), 850)
        self.assertIn("Major depressive disorder, single episode", q)
        self.assertIn("I've felt low for three weeks.", q)
        self.assertIn("Sleep better and feel steadier at work.", q)

        tok = AutoTokenizer.from_pretrained("sentence-transformers/all-MiniLM-L6-v2", local_files_only=True)
        token_ids = tok.encode(q, add_special_tokens=True)
        self.assertLessEqual(len(token_ids), 256)

    def test_chroma_cache_invalidation_on_pdf_change(self):
        rec = create_record(name="Alex", age=30)
        rec["assessment_handoff"] = _sample_handoff()
        ti = build_treatment_input(rec)

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            g_dir = Path(tmp) / "guidelines"
            g_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO_ROOT / "Treatment Planning" / "NICE_Guidelines.pdf", g_dir / "NICE_Guidelines.pdf")
            chroma_dir = Path(tmp) / "chroma_nice"

            r1 = load_guideline_retriever(guideline_dir=g_dir, persist_dir=chroma_dir)
            meta_path = chroma_dir / "index_meta.json"
            self.assertTrue(meta_path.is_file())
            saved = json.loads(meta_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["pdfs"][0]["name"], "NICE_Guidelines.pdf")
            orig_size = saved["pdfs"][0]["size"]
            self.assertGreater(orig_size, 0)
            del r1
            gc.collect()

            saved["pdfs"][0]["size"] = 0
            meta_path.write_text(json.dumps(saved), encoding="utf-8")

            r2 = load_guideline_retriever(guideline_dir=g_dir, persist_dir=chroma_dir)
            rebuilt = json.loads(meta_path.read_text(encoding="utf-8"))
            self.assertEqual(rebuilt["pdfs"][0]["size"], orig_size)
            ctx = retrieve_guideline_context(ti, r2)
            for tag in ("[G1]", "[G2]", "[G3]", "[G4]", "[G5]"):
                self.assertIn(tag, ctx)
            del r2
            gc.collect()

    def test_runtime_env_model_override(self):
        rec = create_record(name="Alex", age=30)
        rec["assessment_handoff"] = _sample_handoff()
        ti = build_treatment_input(rec)

        with (
            patch("integration.treatment_runner.load_guideline_retriever", return_value=object()),
            patch("integration.treatment_runner.retrieve_guideline_context", return_value="[G1] Source: NICE.pdf, page 1\nTest"),
            patch("integration.treatment_runner._generate_plan_gemini", return_value=("Mock plan", None, None)) as mock_gen,
        ):
            with patch.dict(
                os.environ,
                {
                    "TREATMENT_GEMINI_MODEL": "gemini-custom-gen",
                    "TREATMENT_JUDGE_GEMINI_MODEL": "gemini-custom-judge",
                },
                clear=False,
            ):
                out = generate_treatment_plan(ti, backend="gemini")
                self.assertEqual(out["generator_model"], "gemini-custom-gen")
                self.assertEqual(out["judge_model"], "gemini-custom-judge")
                self.assertEqual(mock_gen.call_args.kwargs["generator_model"], "gemini-custom-gen")
                self.assertEqual(mock_gen.call_args.kwargs["judge_model"], "gemini-custom-judge")

            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("TREATMENT_GEMINI_MODEL", None)
                os.environ.pop("TREATMENT_JUDGE_GEMINI_MODEL", None)
                out_default = generate_treatment_plan(ti, backend="gemini")
                self.assertEqual(out_default["generator_model"], DEFAULT_GEMINI_MODEL)
                self.assertEqual(out_default["judge_model"], DEFAULT_GEMINI_MODEL)

    def test_invoke_gemini_fails_fast_on_404_not_found(self):
        class _StubNotFoundLLM:
            def __init__(self):
                self.calls = 0

            def invoke(self, _messages):
                self.calls += 1
                raise RuntimeError("404 NOT_FOUND: models/missing-model not found")

        stub = _StubNotFoundLLM()
        with self.assertRaises(RuntimeError):
            _invoke_gemini_with_retry(stub, [], retries=3)
        self.assertEqual(stub.calls, 1)

    def test_nvidia_backend_env_override_and_wiring(self):
        rec = create_record(name="Alex", age=30)
        rec["assessment_handoff"] = _sample_handoff()
        ti = build_treatment_input(rec)

        with (
            patch("integration.treatment_runner.load_guideline_retriever", return_value=object()),
            patch("integration.treatment_runner.retrieve_guideline_context", return_value="[G1] Source: NICE.pdf, page 1\nTest"),
            patch("integration.treatment_runner._generate_plan_nvidia", return_value=("Mock NVIDIA plan", None, None)) as mock_nv,
        ):
            with patch.dict(
                os.environ,
                {
                    "TREATMENT_NVIDIA_MODEL": "nv-custom-gen",
                    "TREATMENT_JUDGE_NVIDIA_MODEL": "nv-custom-judge",
                },
                clear=False,
            ):
                out = generate_treatment_plan(ti, backend="nvidia")
                self.assertEqual(out["backend"], "nvidia")
                self.assertEqual(out["generator_model"], "nv-custom-gen")
                self.assertEqual(out["judge_model"], "nv-custom-judge")
                self.assertEqual(mock_nv.call_args.kwargs["generator_model"], "nv-custom-gen")
                self.assertEqual(mock_nv.call_args.kwargs["judge_model"], "nv-custom-judge")

            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("TREATMENT_NVIDIA_MODEL", None)
                os.environ.pop("TREATMENT_JUDGE_NVIDIA_MODEL", None)
                out_default = generate_treatment_plan(ti, backend="nvidia")
                self.assertEqual(DEFAULT_NVIDIA_MODEL, "nvidia/nemotron-3.5-lightning-30b-a3b")
                self.assertEqual(out_default["generator_model"], DEFAULT_NVIDIA_MODEL)
                self.assertEqual(out_default["judge_model"], DEFAULT_NVIDIA_MODEL)


class TherapyRunnerTests(unittest.TestCase):
    def test_libraries_and_bm25_with_empty_goals(self):
        libs = load_therapy_libraries()
        self.assertEqual(len(libs["interventions_all"]), 45)
        self.assertEqual(len(libs["psychoeducation_cards"]), 52)
        plan = "Major depressive disorder plan using CBT cognitive restructuring and Behavioral Activation (BA) activity scheduling."
        candidates = retrieve_candidates(plan, [], limit=6, libs=libs)
        self.assertGreater(len(candidates), 0)
        mods = {c["therapy_id"].lower() for c in candidates}
        self.assertIn("cbt", mods)
        self.assertIn("ba", mods)

    def test_apply_state_patch_session1_and_session2_keeps_handoff_immutable(self):
        rec = create_record(name="Alex", age=30)
        rec["assessment_handoff"] = _sample_handoff()
        handoff_before = copy.deepcopy(rec["assessment_handoff"])

        patch1 = StatePatch(
            symptom_updates=[SymptomUpdate(name="insomnia", severity="moderate", description="Wakes at 4am")],
            homework_updates=[HomeworkUpdate(task="10-minute morning walk", status="assigned")],
            therapy_updates=[
                TherapyItemUpdate(
                    therapy="BA",
                    category="target_activities",
                    text="Morning walk outside",
                    status="in_progress",
                )
            ],
            new_goals=["Walk three mornings per week"],
            new_coping_strategies=["Deep breathing before bed"],
            risk_history_note="No acute risk reported during session 1.",
        )
        ts1 = apply_state_patch(rec["therapy_state"], patch1)
        self.assertEqual(len(ts1["symptoms"]), 1)
        self.assertEqual(ts1["symptoms"][0]["name"], "insomnia")
        self.assertEqual(ts1["symptoms"][0]["severity"], "moderate")
        self.assertEqual(ts1["therapy_specific_parameters"]["homework"][0]["status"], "assigned")
        self.assertEqual(ts1["therapy_specific_parameters"]["BA"]["target_activities"][0]["activity"], "Morning walk outside")
        self.assertEqual(ts1["goals"], ["Walk three mornings per week"])
        self.assertEqual(ts1["coping_strategies"], ["Deep breathing before bed"])
        self.assertEqual(ts1["risk_history_notes"], ["No acute risk reported during session 1."])
        self.assertEqual(rec["assessment_handoff"], handoff_before)

        patch2 = StatePatch(
            symptom_updates=[SymptomUpdate(name="insomnia", severity="mild")],
            homework_updates=[HomeworkUpdate(task="morning walk", status="completed")],
        )
        ts2 = apply_state_patch(ts1, patch2)
        self.assertEqual(len(ts2["symptoms"]), 1)
        self.assertEqual(ts2["symptoms"][0]["severity"], "mild")
        self.assertEqual(ts2["therapy_specific_parameters"]["homework"][0]["status"], "completed")

    def test_non_sequential_apply_decision_backup_and_wrap_up_guard(self):
        libs = load_therapy_libraries()
        cids = [r["intervention_id"] for r in libs["interventions_all"][:2]]
        cid_planned, cid_backup = cids[0], cids[1]
        PlanSchema = make_session_plan_schema(cids)
        plan = PlanSchema(
            session_goal="Explore avoidance gently and build momentum.",
            session_objectives=[
                {"phase": "CHECK_IN", "title": "Mood check", "task": "Check mood.", "intervention": "NONE"},
                {"phase": "EXPLAIN_AGENDA", "title": "Agree agenda", "task": "Propose focus.", "intervention": "NONE"},
                {"phase": "WORK", "title": "Core exercise", "task": "Work on avoidance.", "intervention": cid_planned},
                {"phase": "CLOSING", "title": "Wrap up", "task": "Agree next step.", "intervention": "NONE"},
            ],
        )
        self.assertEqual(validate_plan_rules(plan, has_active_homework=False), [])

        planned_guide = DeliveryGuide(
            guidelines=["Anchor in one recent episode.", "Explore avoidance triggers gently."],
            completion_condition="Patient identifies one small step.",
            adapt="If stuck: validate and explore smaller step.",
        )
        backup_guide = DeliveryGuide(
            guidelines=["Offer brief psychoeducation around energy.", "Check resonance."],
            completion_condition="Patient connects pattern.",
            adapt="If low energy: keep brief.",
        )
        rec = create_record(name="Alex", age=30)
        state = {
            "record": rec,
            "plan": plan,
            "objectives": list(plan.session_objectives),
            "effective_session_goal": plan.session_goal,
            "candidate_ids": list(cids),
            "guides": {cid_planned: planned_guide},
            "planned_interventions": {cid_planned},
            "allowed_interventions": set(cids),
            "active_intervention_id": None,
            "dialogue": [{"role": "therapist", "content": "Hi Alex, how have you been?"}],
            "history": [],
            "intervention_events": [],
            "replan_calls": [],
            "last_replan_turn": -10,
            "wrap_up_turns": 0,
            "turn": 1,
            "summary": "",
        }
        state["dialogue"].append({"role": "patient", "content": "I felt drained at work."})
        prompt = build_reasoning_prompt(state)
        self.assertIn("flexible roadmap", prompt)
        self.assertIn(cid_backup, prompt)

        # Turn 1: Activate planned intervention
        d1 = apply_decision(
            state,
            TherapyDecision(next_action="Explore one work episode", intervention_id=cid_planned, session_control="CONTINUE"),
        )
        self.assertEqual(d1.intervention_id, cid_planned)
        self.assertEqual(state["active_intervention_id"], cid_planned)
        self.assertEqual(state["intervention_events"][-1]["event"], "ACTIVE")

        # Turn 2: Dynamic pivot to backup candidate triggers lazy guide build + ACTIVE_BACKUP
        state["turn"] = 2
        d2 = apply_decision(
            state,
            TherapyDecision(next_action="Shift to psychoeducation", intervention_id=cid_backup, session_control="CONTINUE"),
            guide_builder=lambda _id, _act, _rec: backup_guide,
        )
        self.assertEqual(d2.intervention_id, cid_backup)
        self.assertIn(cid_backup, state["guides"])
        self.assertEqual([e["event"] for e in state["intervention_events"][-2:]], ["OFF_PLAN_GUIDE_GENERATED", "ACTIVE_BACKUP"])

        th_msgs = build_therapist_messages(
            state["dialogue"], state["summary"], plan.session_goal, d2, state["guides"][cid_backup], rec, "Ongoing"
        )
        self.assertIn(cid_backup, th_msgs[-1].content)
        self.assertIn("flexible guidelines" if "flexible" in format_delivery_guide(cid_backup, backup_guide).lower() else cid_backup, th_msgs[-1].content)

        # Turn 3 & 4: WRAP_UP twice increments wrap_up_turns; Turn 5 auto-promotes to END_SESSION
        for t in (3, 4):
            state["turn"] = t
            d_wrap = apply_decision(state, TherapyDecision(next_action="Summarize key takeaway", session_control="WRAP_UP"))
            self.assertEqual(d_wrap.session_control, "WRAP_UP")
        self.assertEqual(state["wrap_up_turns"], 2)

        state["turn"] = 5
        d_end = apply_decision(state, TherapyDecision(next_action="Continue wrapping up", intervention_id=cid_backup, session_control="WRAP_UP"))
        self.assertEqual(d_end.session_control, "END_SESSION")
        self.assertIsNone(d_end.intervention_id)
        self.assertEqual(state["intervention_events"][-1]["event"], "PAUSED_OR_FINISHED")

    def test_modality_regex_avoids_false_positives_and_matches_full_names(self):
        matched_cbt = {m for m, pat in MODALITY_PATTERNS.items() if pat.search("evidence-based CBT plan with description".lower())}
        self.assertEqual(matched_cbt, {"cbt"})

        matched_full = {
            m for m, pat in MODALITY_PATTERNS.items() if pat.search("behavioural activation and interpersonal psychotherapy".lower())
        }
        self.assertEqual(matched_full, {"ba", "ipt"})

    def test_retrieve_candidates_strictly_balances_active_modalities(self):
        libs = load_therapy_libraries()
        plan = "CBT cognitive restructuring thought record automatic thoughts core beliefs and Interpersonal Psychotherapy (IPT)"
        raw_top9 = libs["bm25_index"].search(expand_clinical_query(plan), top_k=9)
        self.assertEqual(len(raw_top9), 9)

        candidates = retrieve_candidates(plan, [], limit=9, libs=libs)
        self.assertEqual(len(candidates), 9)
        mods = {c["therapy_id"].lower() for c in candidates}
        self.assertEqual(mods, {"cbt", "ipt"})

    def test_plan_and_replan_validators_enforce_non_sequential_rules(self):
        libs = load_therapy_libraries()
        cid = libs["interventions_all"][0]["intervention_id"]
        PlanSchema = make_session_plan_schema([cid])

        # Require >= 1 WORK intervention ID (cannot all be NONE)
        no_int_plan = PlanSchema(
            session_goal="Test.",
            session_objectives=[
                {"phase": "CHECK_IN", "title": "Mood", "task": "Check.", "intervention": "NONE"},
                {"phase": "EXPLAIN_AGENDA", "title": "Agenda", "task": "Agree.", "intervention": "NONE"},
                {"phase": "WORK", "title": "Explore", "task": "Talk.", "intervention": "NONE"},
                {"phase": "CLOSING", "title": "Close", "task": "Wrap.", "intervention": "NONE"},
            ],
        )
        self.assertTrue(any("WORK objective" in e for e in validate_plan_rules(no_int_plan, has_active_homework=False)))

        # 2 CHECK_INs allowed only when has_active_homework=True
        two_checkin = PlanSchema(
            session_goal="Test.",
            session_objectives=[
                {"phase": "CHECK_IN", "title": "Mood", "task": "Check.", "intervention": "NONE"},
                {"phase": "CHECK_IN", "title": "Homework", "task": "Review.", "intervention": "NONE"},
                {"phase": "EXPLAIN_AGENDA", "title": "Agenda", "task": "Agree.", "intervention": "NONE"},
                {"phase": "WORK", "title": "Work", "task": "Run.", "intervention": cid},
                {"phase": "CLOSING", "title": "Close", "task": "Wrap.", "intervention": "NONE"},
            ],
        )
        self.assertTrue(validate_plan_rules(two_checkin, has_active_homework=False))
        self.assertEqual(validate_plan_rules(two_checkin, has_active_homework=True), [])

        replan = PlanSchema(
            session_goal="Focus on patient's work stress concern.",
            session_objectives=[
                {"phase": "WORK", "title": "Core exercise", "task": "Explore stressor.", "intervention": cid},
                {"phase": "CLOSING", "title": "Wrap up", "task": "Agree homework.", "intervention": "NONE"},
            ],
        )
        self.assertEqual(validate_replan_rules(replan), [])

        bad_replan = PlanSchema(
            session_goal="Missing closing.",
            session_objectives=[
                {"phase": "CHECK_IN", "title": "Mood", "task": "Check.", "intervention": cid},
                {"phase": "WORK", "title": "Core", "task": "Run.", "intervention": "NONE"},
            ],
        )
        errs = validate_replan_rules(bad_replan)
        self.assertTrue(any("CLOSING" in e for e in errs))
        self.assertTrue(any("Non-WORK" in e for e in errs))

    def test_zero_turn_finish_does_not_append_session(self):
        libs = load_therapy_libraries()
        cid = libs["interventions_all"][0]["intervention_id"]
        PlanSchema = make_session_plan_schema([cid])
        plan = PlanSchema(
            session_goal="Minimal plan",
            session_objectives=[
                {"phase": "CHECK_IN", "title": "Mood check", "task": "Check mood.", "intervention": "NONE"},
                {"phase": "EXPLAIN_AGENDA", "title": "Agree agenda", "task": "Set focus.", "intervention": "NONE"},
                {"phase": "WORK", "title": "Core exercise", "task": "Run intervention.", "intervention": cid},
                {"phase": "CLOSING", "title": "Wrap up", "task": "Agree homework.", "intervention": "NONE"},
            ],
        )
        rec = create_record(name="Alex", age=30)
        rec["assessment_handoff"] = _sample_handoff()
        rec["treatment_plan"] = "Use CBT for depression."

        sess = TherapySession(rec)
        sess.session_plan = plan
        sess.session_state = {"plan": plan, "objectives": list(plan.session_objectives), "guides": {}, "intervention_events": [], "replan_calls": []}
        res = sess.finish()
        self.assertIsNone(res["session_archive"])
        self.assertEqual(res["state_patch"], {})
        self.assertEqual(res["state_patch_status"], "skipped")
        self.assertEqual(res["record"]["sessions"], [])

    def test_call_structured_uses_json_schema_then_falls_back_to_json_object(self):
        self.assertIn("reasoning", ROLES)
        self.assertTrue(ROLES["reasoning"]["thinking"])
        self.assertEqual(ROLES["reasoning"]["budget"], 384)

        fenced_reply = '<think>plan reasoning</think>\n```json\n{"next_action": "Explore sleep habits", "session_control": "CONTINUE"}\n```'
        parsed = _parse_structured_json(fenced_reply, TherapyDecision)
        self.assertIsInstance(parsed, TherapyDecision)
        self.assertEqual(parsed.next_action, "Explore sleep habits")
        self.assertEqual(parsed.session_control, "CONTINUE")

        class _FakeResp:
            def __init__(self, content: str):
                self.content = content
                self.response_metadata = {"finish_reason": "stop"}
                self.additional_kwargs = {}

        class _FakeBoundLLM:
            def __init__(self, rf: dict, fail_json_schema: bool, seen: list):
                self.rf = rf
                self.fail_json_schema = fail_json_schema
                self.seen = seen

            def invoke(self, messages):
                self.seen.append((self.rf, messages))
                if self.fail_json_schema and self.rf.get("type") == "json_schema":
                    raise RuntimeError("[400] invalid schema")
                return _FakeResp('{"next_action": "Validate feeling gently", "session_control": "WRAP_UP"}')

        class _FakeNvidiaClient:
            def __init__(self, fail_json_schema: bool):
                self.fail_json_schema = fail_json_schema
                self.seen: list = []

            def bind(self, **kwargs):
                self.seen.append(("bind_keys", tuple(sorted(kwargs.keys()))))
                return _FakeBoundLLM(kwargs["response_format"], self.fail_json_schema, self.seen)

            def with_structured_output(self, _schema):
                raise AssertionError("with_structured_output (guided_json) must not be called for NVIDIA roles")

        primary_client = _FakeNvidiaClient(fail_json_schema=False)
        with patch("integration.therapy_runner._get_nvidia_client", return_value=primary_client):
            out1 = call_structured("planner", TherapyDecision, "sys", "usr")
        self.assertIsInstance(out1, TherapyDecision)
        self.assertEqual(out1.next_action, "Validate feeling gently")
        invoked_rf_1 = [item[0]["type"] for item in primary_client.seen if isinstance(item[0], dict)]
        self.assertEqual(invoked_rf_1, ["json_schema"])
        self.assertFalse(any("guided_json" in keys for tag, keys in primary_client.seen if tag == "bind_keys"))

        fallback_client = _FakeNvidiaClient(fail_json_schema=True)
        with patch("integration.therapy_runner._get_nvidia_client", return_value=fallback_client):
            out2 = call_structured("reasoning", TherapyDecision, "sys", "usr")
        self.assertIsInstance(out2, TherapyDecision)
        self.assertEqual(out2.session_control, "WRAP_UP")
        invoked_items_2 = [item for item in fallback_client.seen if isinstance(item[0], dict)]
        self.assertEqual([rf["type"] for rf, _ in invoked_items_2], ["json_schema", "json_object"])
        self.assertIn("Return ONLY one valid JSON object", invoked_items_2[1][1][1].content)
        self.assertFalse(any("guided_json" in keys for tag, keys in fallback_client.seen if tag == "bind_keys"))

    def test_submit_reply_rollback_rolling_summary_and_failed_state_patch(self):
        libs = load_therapy_libraries()
        cid = libs["interventions_all"][0]["intervention_id"]
        PlanSchema = make_session_plan_schema([cid])
        plan = PlanSchema(
            session_goal="Practice grounding.",
            session_objectives=[
                {"phase": "CHECK_IN", "title": "Mood", "task": "Check mood.", "intervention": "NONE"},
                {"phase": "EXPLAIN_AGENDA", "title": "Agenda", "task": "Set focus.", "intervention": "NONE"},
                {"phase": "WORK", "title": "Work", "task": "Run exercise.", "intervention": cid},
                {"phase": "CLOSING", "title": "Close", "task": "Wrap up.", "intervention": "NONE"},
            ],
        )
        guides = {cid: DeliveryGuide(guidelines=["Explore one recent episode."])}
        rec = create_record(name="Alex", age=30)
        rec["assessment_handoff"] = _sample_handoff()
        rec["treatment_plan"] = "Use CBT for depression."

        sess = TherapySession(rec)
        sess.session_plan = plan
        sess.intervention_guides = guides
        sess.dialogue_history = [{"role": "therapist", "content": "Hello Alex."}]
        sess.history_records = []
        sess.session_state = {
            "record": rec,
            "plan": plan,
            "objectives": list(plan.session_objectives),
            "effective_session_goal": plan.session_goal,
            "candidate_ids": [cid],
            "guides": dict(guides),
            "planned_interventions": {cid},
            "allowed_interventions": {cid},
            "active_intervention_id": None,
            "dialogue": sess.dialogue_history,
            "history": sess.history_records,
            "intervention_events": [],
            "replan_calls": [],
            "last_replan_turn": -10,
            "wrap_up_turns": 0,
            "turn": 0,
            "summary": "",
            "end_reason": "",
            "libs": libs,
            "guide_cache": {},
            "nvidia_model": "mock-nv",
        }
        sess.therapist_runtime = object()

        with (
            patch(
                "integration.therapy_runner.call_structured",
                return_value=TherapyDecision(next_action="Start exploring", intervention_id=cid, session_control="CONTINUE"),
            ),
            patch.object(sess, "_invoke_therapist", side_effect=RuntimeError("provider down")),
        ):
            with self.assertRaises(RuntimeError):
                sess.submit_reply("I'm ready to try")

        # Turn-owned mutations must roll back cleanly on failure
        self.assertEqual(sess.session_state["turn"], 0)
        self.assertEqual(len(sess.dialogue_history), 1)
        self.assertIsNone(sess.session_state["active_intervention_id"])
        self.assertEqual(sess.session_state["intervention_events"], [])

        # Simulate turn 8 triggering update_rolling_summary
        sess.session_state["turn"] = SUMMARY_INTERVAL_TURNS - 1
        with (
            patch(
                "integration.therapy_runner.call_structured",
                return_value=TherapyDecision(next_action="Check feeling", intervention_id=cid, session_control="CONTINUE"),
            ),
            patch.object(sess, "_invoke_therapist", return_value="How did that moment sit with you?"),
            patch("integration.therapy_runner.update_rolling_summary", return_value="- Explored work trigger") as mock_sum,
        ):
            out = sess.submit_reply("It felt overwhelming.")
        self.assertEqual(out["state"], "awaiting_reply")
        self.assertEqual(mock_sum.call_count, 1)
        self.assertEqual(sess.session_state["summary"], "- Explored work trigger")

        # Simulate state_updater returning None on finish()
        with patch("integration.therapy_runner.call_structured", return_value=None):
            res = sess.finish()
        self.assertEqual(res["state_patch_status"], "failed")
        self.assertEqual(res["session_archive"]["mode"], "non_sequential")
        self.assertEqual(res["session_archive"]["final_rolling_summary"], "- Explored work trigger")
        self.assertEqual(res["record"]["sessions"][0]["state_patch_status"], "failed")

    def test_replan_atomicity_cooldown_limit_and_safety_hotline(self):
        libs = load_therapy_libraries()
        cid = libs["interventions_all"][0]["intervention_id"]
        PlanSchema = make_session_plan_schema([cid])
        initial_plan = PlanSchema(
            session_goal="Original session goal",
            session_objectives=[
                {"phase": "CHECK_IN", "title": "Mood", "task": "Check mood.", "intervention": "NONE"},
                {"phase": "EXPLAIN_AGENDA", "title": "Agenda", "task": "Set focus.", "intervention": "NONE"},
                {"phase": "WORK", "title": "Work", "task": "Old task.", "intervention": cid},
                {"phase": "CLOSING", "title": "Close", "task": "Wrap up.", "intervention": "NONE"},
            ],
        )
        old_guide = DeliveryGuide(guidelines=["Old guideline."])
        rec = create_record(name="Alex", age=30)
        rec["assessment_handoff"] = _sample_handoff()
        rec["treatment_plan"] = "Use CBT for depression."

        state = {
            "record": rec,
            "plan": initial_plan,
            "objectives": list(initial_plan.session_objectives),
            "effective_session_goal": initial_plan.session_goal,
            "candidate_ids": [cid],
            "guides": {cid: old_guide},
            "planned_interventions": {cid},
            "allowed_interventions": {cid},
            "active_intervention_id": None,
            "dialogue": [{"role": "patient", "content": "Actually I need help with work stress."}],
            "history": [],
            "intervention_events": [],
            "replan_calls": [],
            "last_replan_turn": -10,
            "wrap_up_turns": 0,
            "turn": 2,
            "summary": "",
            "end_reason": "",
            "libs": libs,
            "guide_cache": {},
            "nvidia_model": "mock-nv",
        }
        tools = {t.name: t for t in build_clinical_tools(state)}

        # If build_delivery_guide raises, plan and last_replan_turn must remain unchanged
        replacement = PlanSchema(
            session_goal="Pivot to urgent work stressor",
            session_objectives=[
                {"phase": "WORK", "title": "Address stressor", "task": "New task.", "intervention": cid},
                {"phase": "CLOSING", "title": "Wrap up", "task": "Confirm plan.", "intervention": "NONE"},
            ],
        )
        with (
            patch("integration.therapy_runner.call_structured", return_value=replacement),
            patch("integration.therapy_runner.build_delivery_guide", side_effect=RuntimeError("guide error")),
        ):
            err_msg = tools["replan_session"].invoke({"stated_preference": "work stressor", "reason": "redirect"})
        self.assertIn("Adapting focus", err_msg)
        self.assertEqual(state["effective_session_goal"], "Original session goal")
        self.assertEqual(state["last_replan_turn"], -10)

        # Valid replan succeeds and updates effective goal & cooldown
        new_guide = DeliveryGuide(guidelines=["New guideline."])
        with (
            patch("integration.therapy_runner.call_structured", return_value=replacement),
            patch("integration.therapy_runner.build_delivery_guide", return_value=new_guide),
        ):
            ok_msg = tools["replan_session"].invoke({"stated_preference": "work stressor", "reason": "redirect"})
        self.assertIn("Focus shifted", ok_msg)
        self.assertEqual(state["effective_session_goal"], "Pivot to urgent work stressor")
        self.assertEqual(state["last_replan_turn"], 2)

        # Cooldown rejects immediate second call
        state["turn"] = 3
        cool_msg = tools["replan_session"].invoke({"stated_preference": "sleep", "reason": "redirect"})
        self.assertIn("Refused", cool_msg)

        # safety_hotline returns hotline and logs event
        hot_msg = tools["safety_hotline"].invoke({})
        self.assertIn("16328", hot_msg)
        self.assertEqual(state["intervention_events"][-1]["event"], "SAFETY_HOTLINE_CALLED")

        # Archiving preserves initial_session_plan vs effective session_plan
        sess = TherapySession(rec)
        sess.session_plan = initial_plan
        sess.session_state = state
        sess.history_records = [{
            "turn": 1,
            "patient": "Ok",
            "therapist": "Great",
            "next_action": "Wrap up",
            "session_control": "END_SESSION",
            "intervention": "NONE",
        }]
        with patch("integration.therapy_runner.call_structured", return_value=StatePatch()):
            fin = sess.finish()
        self.assertEqual(fin["session_archive"]["session_plan"]["session_goal"], "Pivot to urgent work stressor")
        self.assertEqual(fin["session_archive"]["initial_session_plan"]["session_goal"], "Original session goal")
        self.assertEqual(fin["record"]["sessions"][0]["goal"], "Pivot to urgent work stressor")

    def test_full_non_sequential_session_start_submit_finish_lifecycle(self):
        rec = create_record(name="Alex Mercer", age=30)
        rec["assessment_handoff"] = _sample_handoff()
        rec["treatment_plan"] = "CBT cognitive restructuring and thought records for depression."

        class _FakeTherapistMsg:
            def __init__(self, content: str):
                self.content = content

        class _FakeTherapistRuntime:
            def __init__(self):
                self.calls = 0

            def invoke(self, _payload):
                self.calls += 1
                if self.calls == 1:
                    return {"messages": [_FakeTherapistMsg("<think>hidden</think>Let's look at one recent moment together.")]}
                return {"messages": [_FakeTherapistMsg("Take care until next week.")]}

        def _fake_call_structured(role, schema, system_prompt, user_prompt, **kwargs):
            if role == "planner":
                # Pick first candidate ID embedded inside user_prompt schema choices
                cand_match = [
                    r["intervention_id"]
                    for r in retrieve_candidates(rec["treatment_plan"], [], limit=9)
                ]
                cid = cand_match[0]
                return schema(
                    session_goal="Explore unhelpful work thoughts collaboratively.",
                    session_objectives=[
                        {"phase": "CHECK_IN", "title": "Mood check", "task": "Check mood.", "intervention": "NONE"},
                        {"phase": "EXPLAIN_AGENDA", "title": "Set focus", "task": "Propose agenda.", "intervention": "NONE"},
                        {"phase": "WORK", "title": "Thought work", "task": "Explore automatic thought.", "intervention": cid},
                        {"phase": "CLOSING", "title": "Wrap up", "task": "Agree homework.", "intervention": "NONE"},
                    ],
                )
            if role == "delivery":
                return DeliveryGuide(
                    guidelines=["Anchor in a recent situation.", "Examine evidence together."],
                    completion_condition="Patient names a balanced thought.",
                    adapt="If stuck: simplify.",
                )
            if role == "reasoning":
                if "Take care" not in user_prompt and "trying a walk" not in user_prompt:
                    cands = [r["intervention_id"] for r in retrieve_candidates(rec["treatment_plan"], [], limit=9)]
                    return TherapyDecision(
                        next_action="Examine one recent automatic thought concretely",
                        intervention_id=cands[0],
                        session_control="CONTINUE",
                    )
                return TherapyDecision(
                    next_action="Deliver warm closing goodbye",
                    intervention_id=None,
                    session_control="END_SESSION",
                )
            if role == "state_updater":
                return StatePatch(
                    homework_updates=[HomeworkUpdate(task="10-minute walk before dinner", status="assigned")],
                    next_session_topics=["Review evening walk experience"],
                )
            return None

        sess = TherapySession(rec)
        fake_runtime = _FakeTherapistRuntime()
        with (
            patch("integration.therapy_runner.call_structured", side_effect=_fake_call_structured),
            patch("integration.therapy_runner.create_therapist_runtime", return_value=fake_runtime),
        ):
            start_out = sess.start()
            self.assertEqual(start_out["state"], "awaiting_reply")
            self.assertIn("Hello Alex", start_out["text"])
            self.assertIn("good to meet you today", start_out["text"])
            self.assertEqual(len(start_out["intervention_guides"]), 1)

            t1 = sess.submit_reply("Work felt draining all week.")
            self.assertEqual(t1["state"], "awaiting_reply")
            self.assertEqual(t1["text"], "Let's look at one recent moment together.")
            self.assertNotIn("hidden", t1["text"])

            t2 = sess.submit_reply("I'm good trying a walk before dinner this week.")
            self.assertEqual(t2["state"], "complete")
            self.assertEqual(t2["session_control"], "END_SESSION")

            fin = sess.finish()
            self.assertEqual(fin["state_patch_status"], "ok")
            self.assertEqual(fin["session_archive"]["mode"], "non_sequential")
            self.assertEqual(fin["session_archive"]["end_reason"], "reasoning_end_session")
            self.assertEqual(fin["record"]["sessions"][0]["assigned_homework"], ["10-minute walk before dinner"])
            self.assertEqual(fin["record"]["sessions"][0]["next_session_topics"], ["Review evening walk experience"])


class PipelineGateTests(unittest.TestCase):
    def test_clinical_gate_conditions(self):
        clean = _sample_handoff()
        self.assertEqual(check_clinical_gate(clean), [])

        stopped = copy.deepcopy(clean)
        stopped["source"]["stop_reason"] = "patient_stop"
        self.assertEqual(len(check_clinical_gate(stopped)), 1)

        no_dis = copy.deepcopy(clean)
        no_dis["assessment"]["primary_label"] = "NO_DISORDER"
        self.assertEqual(len(check_clinical_gate(no_dis)), 1)

        insuff = copy.deepcopy(clean)
        insuff["assessment"]["primary_label"] = "INSUFFICIENT_INFORMATION"
        self.assertEqual(len(check_clinical_gate(insuff)), 1)

        declined = copy.deepcopy(clean)
        declined["next_step_preference"]["status"] = "declined"
        self.assertEqual(len(check_clinical_gate(declined)), 1)

    def test_treatment_safety_gate_and_resume_gates(self):
        self.assertEqual(check_treatment_gate({"treatment_audit": {"critical_safety_violation": False}}), [])
        self.assertEqual(len(check_treatment_gate({"treatment_audit": {"critical_safety_violation": True}})), 1)
        self.assertEqual(
            check_treatment_gate({"treatment_audit": {"critical_safety_violation": True}, "treatment_review_approved": True}),
            [],
        )

        with tempfile.TemporaryDirectory() as tmp:
            # 1. Resuming paused Stage 1 gate must still block Stage 2 when user declines
            r1_dir = Path(tmp) / "run_clinical_gate"
            rec1 = create_record(name="Alex", age=30, run_id="run_clinical_gate")
            handoff_nd = _sample_handoff()
            handoff_nd["assessment"]["primary_label"] = "NO_DISORDER"
            rec1["assessment_handoff"] = handoff_nd
            save_record(r1_dir / "patient_record.json", rec1)

            with (
                patch("integration.pipeline.run_treatment_stage", side_effect=AssertionError("Should not run treatment")),
                patch("integration.pipeline.run_therapy_stage", side_effect=AssertionError("Should not run therapy")),
            ):
                run_pipeline(resume_dir=r1_dir, force=False, input_fn=lambda _: "n", output_fn=lambda _: None)

            # 2. Resuming into Therapy with critical_safety_violation=True must block Stage 3 unless approved
            r2_dir = Path(tmp) / "run_treatment_gate"
            rec2 = create_record(name="Alex", age=30, run_id="run_treatment_gate")
            rec2["assessment_handoff"] = _sample_handoff()
            rec2["treatment_plan"] = "Flagged draft"
            rec2["treatment_audit"] = {"critical_safety_violation": True}
            save_record(r2_dir / "patient_record.json", rec2)

            with patch("integration.pipeline.run_therapy_stage", side_effect=AssertionError("Should not start therapy")):
                run_pipeline(resume_dir=r2_dir, force=False, input_fn=lambda _: "n", output_fn=lambda _: None)

    def test_no_rate_limiters_in_therapy_runner(self):
        self.assertFalse(hasattr(therapy_runner_mod, "nvidia_rate_limiter"))
        self.assertFalse(hasattr(therapy_runner_mod, "gemini_rate_limiter"))
        self.assertFalse(hasattr(therapy_runner_mod, "InMemoryRateLimiter"))

    def test_assessment_stage_retries_transient_provider_errors_via_get_session(self):
        from assessment_component.service import AssessmentProviderUnavailable
        from assessment_component.harness.providers import InteractiveDeadlineExceeded

        handoff = _sample_handoff()
        fake_turns = {
            "start": {
                "session_id": "a" * 32,
                "state": "awaiting_reply",
                "question_id": "q001",
                "text": "What brings you here today?",
                "accepted_replies": 0,
                "end_reason": None,
                "handoff": None,
            },
            "complete": {
                "session_id": "a" * 32,
                "state": "complete",
                "question_id": None,
                "text": "Of course. We can stop here.",
                "accepted_replies": 1,
                "end_reason": "patient_stop",
                "handoff": handoff,
            },
        }

        class _FakeService:
            def __init__(self, _storage, *, mock=False):
                self.get_calls = 0

            def start_session(self, *, fictional_name, age):
                return dict(fake_turns["start"])

            def submit_reply(self, _sid, *, question_id, text, on_finalizing=None):
                raise AssessmentProviderUnavailable("HTTP 503")

            def get_session(self, _sid):
                self.get_calls += 1
                if self.get_calls == 1:
                    raise InteractiveDeadlineExceeded("Timed out")
                return dict(fake_turns["complete"])

        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "run_retry"
            rec_path = run_dir / "patient_record.json"
            rec = create_record(name="Alex", age=30, run_id="run_retry")
            save_record(rec_path, rec)
            outputs: list[str] = []

            with (
                patch("integration.pipeline.GeminiAssessmentService", _FakeService),
                patch("integration.pipeline.evaluate", return_value={"passed": True, "errors": []}),
                patch("integration.pipeline.time.sleep", return_value=None),
            ):
                updated = run_assessment_stage(
                    run_dir, rec, rec_path,
                    input_fn=lambda _: "Could we stop for today?",
                    output_fn=outputs.append,
                )

            self.assertEqual(updated["assessment_handoff"], handoff)
            self.assertEqual(updated["assessment_meta"]["end_reason"], "patient_stop")
            self.assertTrue(any("Retrying with your saved reply" in line for line in outputs))


if __name__ == "__main__":
    unittest.main()
