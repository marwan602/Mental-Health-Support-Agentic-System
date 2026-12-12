# Integration preflight

Run on 2026-12-08 against `Mental-Health-Support-Agentic-System-main (4).zip`, vendored read-only into `engine/` (the large `Assessment_Diagnosis_Knowledge/` folder is not needed by any of the three modules and was left out). Python 3.14.5, PyTorch 2.15.0, transformers 4.57.6, sentence-transformers 5.1.2. All commands are run from `~/assessment_app` unless stated.

**Result in one line:** every module passes its own tests and the real orchestrator runs all three modules in order. The live provider paths were verified after the keys were added (§5).

## 1. The three modules and the runtime entry point

| # | Module | Real name in the code | Entry point | Needs (live) |
|---|---|---|---|---|
| 1 | Assessment & diagnosis | `assessment_component.gemini_profile.GeminiAssessmentService` (`start_session`, `submit_reply`, `get_session`) | `integration/pipeline.py::run_assessment_stage` | `GOOGLE_API_KEY` (Gemini `gemini-3.5-flash-lite` interviewer, `gemini-3.8-flash` reviewer) |
| 2 | Treatment planning | `integration.treatment_runner.generate_treatment_plan` (NICE guideline PDF → Chroma + MiniLM retrieval → Gemma-4 draft; judge optional) | `integration/pipeline.py::run_treatment_stage` | `GOOGLE_API_KEY`; MiniLM downloads from Hugging Face on first run (no key) |
| 3 | Therapy | `integration.therapy_runner.TherapySession` (`start`, `submit_reply`, `finish`) | `integration/pipeline.py::run_therapy_stage` | `GOOGLE_API_KEY` (therapist agent) and `NVIDIA_API_KEY` (planner, delivery, reasoning, summary and state-updater agents) |

The runtime entry point is `python -m integration.pipeline` (`run_pipeline`). It resolves the stages from the shared `patient_record` (assessment if no handoff, treatment if no plan, then therapy) and supports `--resume`, `--stage` and `--force`. The app does not call `run_pipeline` (it is a terminal program); it calls the same three module APIs through adapters, and `backend/tests/test_pipeline_orchestration.py` drives the real `run_pipeline` itself.

**Judge:** the treatment audit judge was an experiment and is not part of the system. The app always calls `generate_treatment_plan(..., run_judge=False)` (verified in `test_treatment_real_retrieval_and_prompt_with_provider_faked`).

## 2. Handoffs traced

| Handoff | Producer output | Consumer input | Verified by | Result |
|---|---|---|---|---|
| 1 → 2 | `assessment_handoff.json`, schema 0.3.0 (`evidence[]` with quotes and message IDs, `assessment.primary_label`, `planning_context`, `open_questions`, `next_step_preference`, `source.stop_reason`) | `patient_record.build_treatment_input(record)` → `generate_treatment_plan(treatment_input)`; retrieval query built from it | `test_treatment_real_retrieval_and_prompt_with_provider_faked`: the evidence quote and name reach the generator prompt; real NICE passages (`[G1]` tags) are retrieved | PASS |
| 1 → 2 gate | `source.stop_reason`, `primary_label`, `next_step_preference` | `pipeline.check_clinical_gate` (stopped by patient, `NO_DISORDER`, `INSUFFICIENT_INFORMATION`, declined next step) | `test_gate_matches_the_engine_and_covers_branches` (the app's copy of the gate equals the engine's for all five cases); `test_branch_gate_declined_pauses_before_treatment` | PASS |
| 2 → 3 | `treatment_plan` text with a `### WEEKLY SESSION TIMELINE` | `record["treatment_plan"]` → `TherapySession.start()` (retrieves interventions from the 45-item CBT/BA/IPT libraries, plans an agenda, builds delivery guides) | `test_therapy_real_orchestration_with_providers_faked`; `test_branch_gate_forced_runs_all_three_modules_and_resumes` | PASS |
| 3 → state | `finish()` → `StatePatch` merged into `therapy_state` (homework, CBT/BA/IPT items, goals, coping, next-session topics, risk note) and a `sessions[]` entry | next session's `build_previous_session_summary(record)` | same tests, including session 2 on `--resume` | PASS |
| Immutability | `assessment_handoff` | never edited by modules 2 or 3 | both tests compare the handoff before and after | PASS |

## 3. Commands and results

| # | Command | What it checks | Result |
|---|---|---|---|
| 1 | `python3 -m venv .venv && cd engine && ../.venv/bin/python -m pip install -r integration/requirements.txt fastapi "uvicorn[standard]" python-multipart httpx pytest` | all three modules' dependencies install on Python 3.14 | **PASS** (no pins needed beyond the package's own) |
| 2 | `cd engine/Assessment_Diagnosis_Integration && ../../.venv/bin/python -B -m unittest discover -v` | Module 1's own tests: retry, restart, half-written turn, handoff schema, audit, stop at opening, out-of-scope, judge blinding, Gemini fast path | **PASS** 7/7 (offline provider fixtures inside the package) |
| 3 | `cd engine && ../.venv/bin/python -B -m unittest discover -s integration -v` | the package's own seam tests (30): record contract, treatment parsing, **real `NICE_Guidelines.pdf` retrieval and Chroma cache invalidation**, therapy controller, replan, state patch, clinical gate, treatment safety gate | **PASS** 30/30 in 41 s (first run downloaded the MiniLM model) |
| 4 | `cd backend && ../.venv/bin/python -m pytest tests -q` | the app's own tests: 39 | **PASS** 39/39 (see below) |
| 5 | `cd backend && ../.venv/bin/python tests/smoke_restart.py` | a real server process is killed with SIGKILL mid-assessment and mid-therapy and restarted | **PASS** 9/9 |
| 7 | `cd backend && ../.venv/bin/python -u tests/e2e_ui.py` | real Chrome drives the real UI against the real backend: sign up, assessment with the safety screen, results, plan, therapy session, summary, practice on Home, server killed and restarted, end-early branch, clinician queue, assessment review, plan approval (refused without rationale), session detail, patient sees the approved plan | **PASS** 23/23 (fixture mode) |
| 6 | `HAWEN_MODE=live` server without keys: `GET /api/health`, `POST /api/assessments` | live mode fails clearly, not mysteriously | **PASS** (`MISSING_KEYS`, HTTP 503, names the missing key) |

The 39 backend tests are: 25 assessment contract tests (CT-01…CT-18 as built: start, validation, reply advance, duplicate and conflicting retry, stale question, resume, out-of-scope, stop at opening, completion with schema-valid handoff, error mapping) run against **both** the stand-in and the engine's own mock mode; 5 tests on the real treatment and therapy code with providers faked (plan parser against a real generated plan, real retrieval and prompt, real therapy orchestration, gate parity, stateless stand-in); 2 on the real `run_pipeline` orchestrator (gate declined, gate forced then all three modules then `--resume` session 2); 3 on job recovery (including a job that crashes unexpectedly: the item is marked failed instead of leaving the patient waiting); 4 end-to-end API journeys (auth and CSRF guards, the full patient journey, clinician review, end early with no plan).

## 4. What is real and what is a fixture

| Check | Module code | Provider (model) | Kind of fixture |
|---|---|---|---|
| Assessment unit tests, contract tests `[mock]` | **real** | engine's own offline `MockClient` | provider fixture |
| Assessment contract tests `[fixture]`, end-to-end API tests | **replaced** by `FixtureAssessment` | none | **whole-module fixture** (scripted interviewer that builds a schema-valid handoff from the patient's own words) |
| Treatment: `test_treatment_real_retrieval…`, `run_pipeline` tests | **real** (retrieval over the real PDF, prompt, header, adapter, parser) | `_generate_plan_gemini` faked | provider fixture |
| Treatment: end-to-end API tests | **replaced** by `FixtureTreatment` (template plan in the generator's format) | none | **whole-module fixture** |
| Therapy: `test_therapy_real_orchestration…`, `run_pipeline` tests | **real** (`TherapySession`: planner schema, retrieval, controller, state merge) | `call_structured`, `create_therapist_runtime` faked | provider fixture |
| Therapy: end-to-end API tests | **replaced** by `FixtureTherapy` (scripted, stateless) | none | **whole-module fixture** |
| Any live call to Gemini, Gemma or Nemotron | real | real | **UNVERIFIED**: no keys in this environment |

## 5. Live providers (verified 9 December 2026)

Keys were added after the first preflight, and the live paths were then verified. Results are in `SOFTWARE_DESIGN_DOCUMENT.md` §11.4:

- Module 1 (Gemini): adapter contract tests 13/13 live; a real adaptive interview of 11 answers completed in 89 s with a provisional label and 15 evidence quotes, each found in its cited message.
- Module 2 (NICE retrieval + Gemma): live plans generated in 134 s and 157 s (12 and 8 weeks); the parser handled both; the patient view stripped clinician-only notes.
- Module 3 (Nemotron + Gemma): live sessions with an agenda, 5–9 s turns, a state patch with homework and next-session topics; session 2 opened from the saved plan and memory.
- Whole journey: `live_journey.py` 16/16 through the app's API; `e2e_live_ui.py` 10/10 in real Chrome.

Run on a free-tier Google key (15 requests per minute per model) the app waits and retries by itself. Findings from the live runs are in the defect log (§11.3 of the dossier).

## 6. Defects and decisions found during preflight

| Finding | Action |
|---|---|
| `integration/requirements.txt` contains `-e ./Assessment_Diagnosis_Integration`, which only resolves from `engine/` | install command above runs from `engine/`; recorded in `run.sh` message and README |
| `pipeline.run_assessment_stage` hard-codes `mock=False`, so the pipeline cannot run the assessment offline | not changed (it preserves the reviewed workflow); the app's adapter supports `live` and the engine's own `mock` mode, and the pipeline test patches the constructor |
| `TherapySession` keeps its session in memory: it cannot resume after a restart and has no idempotency | adapter adds per-turn idempotency and, if the live object is lost, closes the session with the saved turns (`SESSION_LOST` → `interrupt`); the scripted stand-in is stateless and fully resumable |
| Treatment and therapy have no offline mode at all | whole-module stand-ins (`FixtureTreatment`, `FixtureTherapy`) so the whole app can be built and demonstrated without keys; clearly named and switchable per module with `HAWEN_<MODULE>_MODE` |
| The new therapy module is non-sequential (decisions are `CONTINUE` / `WRAP_UP` / `END_SESSION`, no per-objective completion) | the session screen's step labels follow the decision: `WRAP_UP` or `END_SESSION` → wrap-up, an active intervention → practice, first turn → check-in, otherwise agenda (this replaces the objective-complete stepper in the Phase 1 spec) |
| The new assessment is Gemini-based (the Phase 1 reference was NVIDIA) | adapter wraps `GeminiAssessmentService`; the Phase 1 contract tests pass unchanged |
