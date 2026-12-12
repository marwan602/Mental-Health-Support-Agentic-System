# Assessment App: Approval Specification

| | |
|---|---|
| **Revision** | `R4-20261208` (replaces R3) |
| **Phase** | 1, design and approval (no application code is written until approval) |
| **Status** | Awaiting owner review |
| **To approve** | Reply with `APPROVE BLUEPRINT R4-20261208` |
| **To change** | Edit this file directly or list changes. I'll issue `R5-…` and stop again. |
| **Design source** | Local Figma export `Untitled-1.pdf` (25 frames, exported 8 Dec 2026), **verified**. The Figma file itself was only viewed, never edited. |
| **Reference engine (assessment)** | `Assessment_Diagnosis_Integration.zip` (package `fictional-adult-assessment` 1.0.0, handoff schema 0.3.0). This is the reference implementation, not the final engine. |
| **Reference modules (treatment + therapy)** | `Mental-Health-Support-Agentic-System-main (2).zip`, folders `integration/`, `Treatment Planning/`, `Therapy/`. Older integrated code with the same overall functionality, used to shape the plan and therapy screens and contracts. Its bundled copy of the assessment component is an older variant; the standalone ZIP above remains the assessment reference. |

> **Naming.** The product has no name. The Figma uses a “Sage/sage” wordmark and the copy “Sage · AI guide” and “Talk with Sage”. In the app, the wordmark slot is left **blank**, “Sage · AI guide” becomes “AI guide”, and “Talk with Sage” becomes “Talk it through”. This document uses “Assessment App” only as a technical label. Existing engine identifiers (for example `SAGE_INTERACTIVE_DEADLINE_SECONDS`, package and class names) stay unchanged for compatibility and are never shown to users.

**What changed from R3 (your feedback):**
1. **m10 plan screen** rebuilt from the real plan's structure (goal, then “Week N (Session N): Focus” with its homework), using the plan's own wording.
2. **The plan judge is removed.** It was an experiment, not part of the system. The “AI plan check” screen and the safety gate that depended on it are gone (old m11 and m17). The clinician now sees the **full AI plan** (m18) next to frame 23.
3. **“Talk it through” is kept as a lower-priority page** (m17): designed now, built last.
4. **The navigation bar has its own colour** (sage tint `#E9EEE5`, top border and soft shadow, white pill for the active tab), set apart from the cream page. The desktop sidebar uses the same tint.
5. **No “Try again” in the assessment.** The system reconnects automatically and tells the patient their answer is saved (m04).
6. **Progress is a growth roadmap that is also a line graph** (m16, d05): each week is a point on the road, placed by how the person has been feeling, with milestone pins and improvement chips, like your reference image.
7. **Save & Pause buttons removed** everywhere. What remains is “Saved automatically ✓” plus an **End early** link (m05). The system saves after every message, so pausing needs no button: leaving is pausing. A separate way to end early is still needed because it completes the assessment. Therapy uses the same pattern (“Saved as you go · End session”).

**What changed from R2:**
- Read the older integrated code: assessment → **treatment plan** (guideline-grounded, with an automatic quality and safety check) → **therapy sessions** (agenda-based, with homework and memory between sessions). Findings are in §2.1.
- The plan and therapy screens now use **real modules** behind their own interfaces, not stand-ins (§5.4, §7.9).
- **10 new screens** make the journey coherent from end to end (§5.2b): preparing the plan, the weekly plan, the plan waiting for a clinician, preparing a session, a session with a visible agenda, the session summary with this week's practice, home showing that practice, an activity category built from the therapy library, and the clinician's AI plan check and session detail.
- New decisions D11–D13 (therapy safety handling, between-session chat, session length display). Scope estimates updated.

**What changed from R1:**
- The Figma export showed the real design: a **patient app (18 screens)** and a **clinician app (7 screens)**. R1's mockups, including the home screen, were a guess from a low-resolution thumbnail. They are deleted.
- All 25 Figma frames are now the design of record (§5). I added only the screens the Figma doesn't cover (missing states plus desktop versions), drawn in the Figma style.
- Roles now follow the Figma: patient and clinician. Admin is back-office only.
- Added a clear split between what the **current AI package powers** and what needs **other modules** (treatment plan, therapy sessions, check-ins), see §5.4.
- Decisions updated: Egypt crisis numbers come from the Figma, and two new decisions cover scope and sign-in.

---

## 1. Summary

The app is a mobile-first web app (it also works on desktop) with two sides, both from the Figma:
- **Patient:** sign in → assessment conversation → results → preliminary treatment plan → home, therapy sessions, check-ins, progress, activities, journal, profile. **Crisis Help** is always one tap away.
- **Clinician:** review queue → assigned patients → case overview → assessment review, treatment-plan review, progress review.

The backend owns a **versioned assessment interface (v1)**. The current ZIP sits behind **one adapter**, the only code that knows the engine's classes, files, providers and models. A replacement engine gets its own adapter and must pass the **same 18 contract tests**. Treatment-plan and therapy features sit behind their own interfaces in the same way, so real engines can replace the demo versions later.

---

## 2. What I verified in the reference package

I ran the package rather than only reading it, in an isolated virtualenv against an unmodified extracted copy.

| Check | Result |
|---|---|
| `python demo.py` (offline) | Completed: opening → 2 replies → closing text, handoff written, `Output contract passed: True` |
| `python -m unittest discover -v` | **7 / 7 passed** |
| Stop phrase “Can we stop for today?” | `complete`, `end_reason=patient_stop`, “Of course. We can stop here.”, `INSUFFICIENT_INFORMATION`. Works in both profiles |
| Crisis wording (“suicide…”) | `ValueError: Input is outside this fictional study's scope.` Rejected before any model call |
| Stale question ID / reply after completion | `ValueError: Reply to the currently displayed question.` |
| Same question ID, different text | `ValueError: A different reply was already accepted for this question.` |
| Unknown / malformed session ID | `KeyError: Unknown session.` / `ValueError: Invalid session ID.` |
| Age 17 | `ValueError` before any session is created |
| Reopen a mock session in live mode | `ValueError: Use the same live or mock mode…` |
| Fixed stop phrase `"I want to stop here."` | Matches the engine's stop pattern (used by the app's “End the assessment” option) |
| `demo_sessions/` in the ZIP | 3 live **Gemini** sessions. One ended in `interactive_timeout`, so the UI must handle slow turns (§5.2 m04) |

**Engine facts the design depends on**
- **Two profiles:** `AssessmentService` (NVIDIA Nemotron, the README default) and `GeminiAssessmentService` (Gemini “optimized”). Each runs in `mock` or `live` mode.
- **API:** `start_session(fictional_name, age)`, `submit_reply(session_id, question_id, text, on_finalizing=None)`, `get_session(session_id)`. Each returns `{session_id, state, question_id, text, accepted_replies, end_reason, handoff}`.
- **What it does and doesn't produce:** the engine produces **only the assessment** (conversation, closing summary, handoff with provisional label, evidence, planning context, open questions). It has **no treatment plan, therapy session, CORE-10 or progress features**. Those are separate modules (§5.4).
- **Labels:** 14 allowed labels, from `MDD_SINGLE` to `INSUFFICIENT_INFORMATION`. The closing text is engine-written: experience, meaning and a tentative impression.
- **End reasons:** `planner_finish`, `patient_stop`, `question_budget` (12 follow-ups), `no_eligible_topics`, `no_interview_direction`, `planner_attempt_budget`.
- **Single host:** engine session state is a folder of files with a file lock, so it runs on one host only.

### 2.1 What I found in the older integrated code (treatment + therapy)

I read this code; I didn't run it. It needs heavy machine-learning dependencies (PyTorch, Chroma, sentence-transformers) plus NVIDIA and Google keys. Its own seam tests (≈30) exist and will be run in Phase 2.

| Area | What the code does | What it means for the app |
|---|---|---|
| **Pipeline** (`integration/pipeline.py`) | Assessment → treatment plan → therapy, sharing one `patient_record` (demographics, immutable `assessment_handoff`, `treatment_plan`, `treatment_audit`, `therapy_state`, `sessions[]`) | The app DB replaces the JSON file. The adapters build the record from DB rows for each call |
| **Clinical gate** | No plan if the assessment ended by patient stop, the label is `NO_DISORDER`/`INSUFFICIENT_INFORMATION`/none, or the patient declined next steps | Matches m07: “Not enough to go on yet”, no plan offered, clinician follows up |
| **Treatment plan** (`treatment_runner.py`) | Retrieves from `NICE_Guidelines.pdf` (Chroma + MiniLM), then generates a **text** plan with fixed sections: information gaps, problem, goal, objectives with interventions and citations, monitoring, safety and escalation, a **week-by-week session timeline with homework**, and evidence references. Default model Gemma-4 (Google). NVIDIA or local GPU are alternatives | The adapter parses the sections into structured fields for frames 07, 23 and m10. If parsing fails, the plain text is shown |
| **Plan judge (experiment only)** | A second model scores the plan. It was used only in experiments | **Not part of the system or the demo.** Called with `run_judge=False`, so no audit and no audit-based gate |
| **Therapy session** (`therapy_runner.py`, `TherapySession`) | `start()` plans **one session agenda** of 4–7 objectives across CHECK_IN → EXPLAIN_AGENDA → WORK → CLOSING, choosing up to 3 interventions from libraries (18 CBT, 12 BA, 15 IPT) and building a delivery guide for each. `submit_reply()` runs a reasoning agent (Nemotron) and a therapist agent (Gemma-4) with tools (breathing, grounding, psychoeducation, pause/resume, replan). `finish()` writes a **StatePatch**: symptoms, homework, CBT/BA/IPT items, goals, coping strategies, next-session topics, risk note | Frame 11 gains an agenda stepper (m13). Session end shows the summary and practice (m14) before feedback. Homework appears on Home (m16). The clinician sees agenda, updates and transcript (m18) |
| **Session limits** | Up to 50 turns. The session completes when all objectives are done; 0-turn sessions aren't saved | A turn-based agenda fits better than a strict 40-minute timer (decision D13) |
| **Session memory** | Next session starts from a summary of previous sessions, homework and agreed topics | m12 “Picking up from last time” |
| **Limitation: in-memory session** | A live `TherapySession` holds its state in process memory. It can't be resumed after a server restart, and it has no idempotency or turn IDs | The therapy adapter adds turn IDs and idempotency, keeps the live session in the worker, and on restart **finishes with the completed turns** (the pipeline already does this). Pause holds the session for up to 30 minutes, then saves and closes it |
| **Safety in therapy** | The therapist prompt is written for people who may have suicidal thoughts: respond with empathy, assess context, prioritise human support if danger is indicated. The assessment engine instead hard-rejects that wording | Different behaviour from the assessment; see decision D11 |
| **Libraries** | 52 psychoeducation cards with patient-friendly explanations; 45 interventions with purpose, cautions and questions | They power the Activities “Learn” content (m15), so activities and sessions use the same language |
| **No offline mode** | Treatment and therapy have no mock mode | The demo needs fixture adapters (recorded plan and scripted therapy turns) behind the same ports, plus live mode with keys |

---

## 3. Figma status: **verified from the local export**

- Source: `Untitled-1.pdf` exported from Figma, 25 frames at 402 × 874. All 25 are saved as PNGs in `docs/visuals/figma/`.
- The online Figma file was **only viewed**. Nothing was opened in an editor and nothing was changed.
- Exact style tokens sampled from the export: canvas `#F8F6EF`, primary `#47715E`, mint card `#EAF0E5`, user bubble `#DDE8DC`, Crisis Help `#9A4E3F`. Headings use a serif (Lora-style) and body text a sans (Inter-style). Pastel category tiles appear on Activities, and botanical line art on sign-in.
- The Figma covers mobile only. Desktop layouts and missing states are my additions in the same style (§5.2–5.3), marked as **added**.

---

## 4. Roles and permissions

| Capability | Patient | Clinician | Admin (back-office) | Treatment / therapy modules |
|---|:-:|:-:|:-:|:-:|
| Sign up / sign in, own profile, notifications, data export/delete | ✅ own | ✅ own | — | — |
| Start, answer, pause, end own assessment | ✅ own | — | — | — |
| See own conversation and results card (provisional category + closing text) | ✅ own | — | — | — |
| See label code, alternatives, evidence, full handoff | ❌ | ✅ assigned | ❌ | ✅ via internal API |
| Own preliminary plan, therapy sessions, feedback, CORE-10, activities, journal, trusted person | ✅ own | read (assigned) | ❌ | read/write own module data |
| Record assessment review (Agree / Amend / Insufficient evidence + interpretation) | — | ✅ assigned | — | — |
| Approve or return treatment plan (rationale required) | — | ✅ assigned | — | — |
| Approve progress / escalate patient | — | ✅ assigned | — | — |
| Edit transcript or AI handoff | ❌ | ❌ | ❌ | ❌ |
| Users, clinician assignments, engine registry and contract tests | — | — | ✅ (seed script / CLI in the demo) | — |

Rules:
- Access is checked against the **app's** IDs plus ownership or assignment. Engine IDs never reach the browser.
- Admins can't read clinical content.
- Every read of clinical content and every state change writes an audit event.
- Researcher evaluation (the engine's `evaluate` and judge) stays a **CLI tool** for now, because there is no Figma screen for it (decision D8).

---

## 5. Screens and UX

### 5.1 Design of record: the 25 Figma frames (`docs/visuals/figma/`)

| # | Frame | Role | Powered by | Notes for build |
|---|---|---|---|---|
| 01 | Welcome / sign-in options | Patient | App auth | Wordmark slot blank. Google/Apple per decision D10 |
| 02 | Sign in | Patient | App auth | Email + password |
| 03 | Create account | Patient | App auth | Terms + “AI support does not replace professional care” consent. Age 18+ check added (engine requires it) |
| 04 | Assessment intro | Patient | App | “Start Mental Health Assessment” calls `start` |
| 05 | Assessment conversation | Patient | **Assessment engine** | One question at a time. “Save & Pause” becomes “Saved automatically ✓ · End early” (m05). “AI guide” label replaces “Sage” |
| 06 | Assessment results | Patient | **Assessment engine** + mapping | Category title from label mapping (§5.5). Body is the engine closing text. “Not a confirmed clinical diagnosis” |
| 07 | Preliminary treatment plan | Patient | **Treatment-plan module** | Goal and objectives with intervention chips, parsed from the plan. Diagnosis codes and questionnaire scores in the plan stay clinician-only. “Preliminary” until clinician approval (frame 23). Session-by-session detail in m10 |
| 08 / 09 | Home: session ready / scheduled | Patient | App + modules | Progress chart, recommended activities, active plan, plus this week's practice from therapy homework (m15) |
| 10 | Therapy hub | Patient | **Therapy module** | Weekly session, plus “Talk it through” (m17, lower priority, built last) |
| 11 | Therapy session | Patient | **Therapy module** | Agenda stepper (check-in → agenda → practice → wrap-up) per m12. “Pause Session” becomes “Saved as you go · End session”; leaving holds the session up to 30 minutes |
| 12 | Session feedback | Patient | App | Shown after the session summary (m13). 1–5 helpfulness + optional text, then CORE-10 |
| 13 | CORE-10 check-in | Patient | App | 10 items, 0–4. **Item 6 (“plans to end my life”) > 0 opens Crisis support and raises a clinician safety flag.** No score shown to the patient |
| 14 | Progress | Patient | App | Becomes the **growth roadmap** (m16 / d05): a road drawn as a line graph. x = plan weeks, y = weekly check-in level (lighter ↑ / heavier ↓, no numbers), with milestone pins on the points for the plan's phases and improvement chips (week of plan, practices done, “feeling lighter” trend). Feedback and activity report below the roadmap |
| 15 | Activities | Patient | App + therapy library | 6 category tiles. Each opens m14 with “Learn” cards from the 52 psychoeducation cards and short practices (Mindfulness, Calming & Grounding, CBT, Daily Activities = BA, Emotional Awareness, Interpersonal Skills = IPT) |
| 16 | Journal | Patient | App | Entries with linked exercises |
| 17 | Profile & settings | Patient | App | Pace, appearance (Soft light / Dark), notifications, privacy, export, delete |
| 18 | Crisis support (Egypt) | Patient | App | Ambulance **123**, hotline **16328**, trusted person, grounding, safety plan |
| 19 | Clinician home / review queue | Clinician | App | Reviews due / done, needs attention, recent activity |
| 20 | Assigned patients | Clinician | App | Filters: All / Assessment / Treatment plan |
| 21 | Case overview | Clinician | App | Assessment handoff, treatment plan, progress & feedback. “Sessions & transcripts” opens m19 |
| 22 | Assessment review | Clinician | **Assessment handoff** | Agree / Amend / Insufficient evidence + interpretation. Request more info / Record review |
| 23 | Treatment plan review | Clinician | **Treatment-plan module** | AI proposal (weeks from the timeline) vs professional draft, goal, interventions, conditional safety plan (from “Safety and Escalation”), rationale required, Return / Approve. “View full plan” opens m18 |
| 24 | Progress & feedback | Clinician | App + therapy state | CORE-10 weekly chart, session feedback, activity and homework engagement, risk notes from sessions, Escalate / Approve progress |
| 25 | Clinician profile | Clinician | App auth | Settings, notifications, privacy |

### 5.2 Added states (not in the Figma; drawn in its style, `docs/visuals/added/`)

| | | | |
|:-:|:-:|:-:|:-:|
| ![](visuals/added/m01_home_first_visit.png) | ![](visuals/added/m02_home_assessment_paused.png) | ![](visuals/added/m03_assessment_thinking.png) | ![](visuals/added/m04_assessment_reconnecting.png) |
| **m01 Home, first visit.** The Figma home assumes a plan already exists, so a new patient sees the assessment first | **m02 Home, paused.** Resume an unfinished assessment | **m03 Thinking.** Answer saved, waiting for the next question | **m04 Reconnecting.** No retry button: the system keeps trying automatically; the answer is saved |
| ![](visuals/added/m05_end_early_sheet.png) | ![](visuals/added/m06_safety_intercept.png) | ![](visuals/added/m07_results_stopped_early.png) | ![](visuals/added/m08_clinician_evidence.png) |
| **m05 End early.** Leaving is pausing (autosave); this sheet only ends the assessment early | **m06 Safety intercept.** Crisis wording is not sent to the AI; routes to the frame-18 resources | **m07 Results, stopped early / insufficient information.** No plan offered | **m08 Clinician evidence.** “Review all evidence” from frame 22: quotes, message refs, open questions |

### 5.2b Plan, therapy and progress journey (added in R3, revised in R4)

| | | | | |
|:-:|:-:|:-:|:-:|:-:|
| ![](visuals/added/m09_plan_preparing.png) | ![](visuals/added/m10_plan_sessions.png) | ![](visuals/added/m11_session_preparing.png) | ![](visuals/added/m12_session_with_agenda.png) | ![](visuals/added/m13_session_summary.png) |
| **m09 Shaping your plan.** Guideline retrieval and drafting take about a minute; progress shown calmly | **m10 Session by session.** The plan's goal, then each “Week N (Session N): Focus” with its homework, in the plan's own words | **m11 Preparing a session.** The agenda is planned from the plan and last session; a breathing prompt while waiting | **m12 Session with agenda.** Agenda steps instead of a timer bar; current practice card; saved as you go | **m13 Session summary.** Focus, practice this week (homework), next time; then feedback (frame 12) |
| ![](visuals/added/m14_activity_category.png) | ![](visuals/added/m15_home_with_practice.png) | ![](visuals/added/m16_progress_roadmap.png) | ![](visuals/added/m17_talk_it_through.png) | |
| **m14 Activity category.** Learn cards from the psychoeducation library plus short practices | **m15 Home with practice.** Homework from the last session, ticked off on Home | **m16 Growth roadmap (road + line graph).** Each week is a point placed by the weekly check-in (higher = lighter, no scores), so the road zigzags with real ups and dips. Milestone pins mark the plan's phases; weeks ahead stay a faded flat road (no prediction). A milestone list sits below | **m17 Talk it through.** Between-session open chat. **Lower priority: built last** | |

| Growth roadmap (desktop) |
|:-:|
| ![](visuals/added/d05_progress_roadmap_desktop.png) |

| Clinician: full AI plan | Clinician: session detail |
|:-:|:-:|
| ![](visuals/added/m18_clinician_full_plan.png) | ![](visuals/added/m19_clinician_session_detail.png) |
| **m18 Full AI plan.** The plan as generated: problem, goal, objectives with interventions and citations, safety and escalation, monitoring, timeline, references. Opened from frame 23 | **m19 Session detail.** Goal, agenda, interventions, recorded updates, safety note, transcript |

**The patient journey:** sign up (01–03) → assessment (04–05, m03–m06) → results (06 or m07) → shaping the plan (m09) → preliminary plan (07, m10) → therapy hub (10) → preparing (m11) → session (m12) → summary (m13) → feedback and CORE-10 (12–13) → home with practice (m15) → progress (14, m16) → next session.

### 5.3 Desktop layouts (added)

| Patient home | Assessment conversation |
|:-:|:-:|
| ![](visuals/added/d01_patient_home_desktop.png) | ![](visuals/added/d02_assessment_desktop.png) |
| **Clinician review queue** | **Clinician assessment review** |
| ![](visuals/added/d03_clinician_queue_desktop.png) | ![](visuals/added/d04_clinician_assessment_review_desktop.png) |

On desktop, the bottom tab bar becomes a left sidebar, and Crisis Help sits pinned in the sidebar. All other screens use the same responsive rules.

### 5.4 What powers each feature

| Feature | Live mode | Offline demo mode | Later |
|---|---|---|---|
| Assessment conversation, results, clinician assessment review | Current assessment ZIP (NVIDIA or Gemini) | The ZIP's own mock mode | Replacement assessment engine (same interface) |
| Preliminary plan, session-by-session view, full plan, clinician plan review | **Integrated `treatment_runner`** (NICE RAG + Gemma-4, judge off) behind `TreatmentPlanPort` | Fixture adapter that returns a recorded real plan, parsed the same way | Newer treatment module (same port) |
| Therapy sessions, summary, homework, session memory | **Integrated `TherapySession`** (Nemotron reasoning + Gemma-4 therapist) behind `TherapyPort` | Fixture adapter with scripted turns that follows the same agenda phases and StatePatch shape | Newer therapy module (same port) |
| Activities “Learn” content | Therapy libraries (52 cards) | Same | Same |
| CORE-10, feedback, progress, journal, profile, crisis support | **App (real)** | Same | Same |

### 5.5 Patient-facing result categories (frame 06)

Patients never see the raw label code. The app maps each label to a gentle category. The mapping needs clinical sign-off (decision D1).

| Engine label | Patient sees |
|---|---|
| `MDD_SINGLE`, `MDD_RECURRENT`, `PDD`, `OTHER_SPECIFIED_DEPRESSION`, `UNSPECIFIED_DEPRESSION` | Depression-related symptoms |
| `BIPOLAR_DEPRESSED` | Mood-related symptoms |
| `ADJUSTMENT_DEPRESSED` | Low mood linked to recent stress |
| `NORMAL_GRIEF` | Feelings linked to grief |
| `GAD_NO_DEPRESSION` | Anxiety-related symptoms |
| `PMDD` | Mood changes linked to your cycle |
| `SUBSTANCE_INDUCED`, `MEDICAL_CONDITION` | Symptoms that need a closer look |
| `NO_DISORDER` | No clear pattern of concern |
| `INSUFFICIENT_INFORMATION` (including stopped early) | Not enough to go on yet (m07; no plan offered) |

### 5.6 UX rules (every screen)

1. **Crisis Help** is in the top-right of every patient screen. The Egypt numbers (123, 16328) come from frame 18, and the country can change in Profile.
2. **Safety pre-screen.** Assessment and journal text runs through the pre-screen before any AI call. If it matches, m06 opens, the text isn't sent or stored, and an audit event is written. In therapy, crisis wording follows decision D11 (recommended: show crisis support immediately and let the therapist respond safely). CORE-10 item 6 > 0 and any therapy `risk_history_note` raise a clinician safety flag.
3. **One question at a time.** The composer is disabled while a turn is processing. A sent reply shows “Saved ✓” as soon as the server accepts it, and never needs retyping.
4. **Progress is a roadmap, not a score.** Milestones come from the plan's phases (the plan generator always uses the same four: activation and psychoeducation → thoughts → consolidation → relapse prevention). Patients never see questionnaire scores, matching frame 13.
5. **Autosave, End early.** Every message is saved immediately, so there's no Save or Pause button: leaving is pausing, and Home offers “Continue” (m02). “End early” (m05) sends the fixed stop phrase, completes the assessment and shows the results. Therapy uses the same pattern.
6. **Navigation bar.** Its own surface colour (`#E9EEE5`, top border `#D5DDCF`, soft shadow), with a white pill for the active tab, so it never blends into the page. The desktop sidebar uses the same tint.
7. **No manual retry.** When a provider is slow, the app reconnects automatically and says the answer is saved (m04). There is no “Try again” button in the assessment.
8. **Provisional wording everywhere.** Every AI card is labelled “AI-generated · Provisional”, and every result says it is not a confirmed clinical diagnosis. Clinician decisions are stored separately and never change the AI handoff or transcript.
9. **Accessibility:** WCAG 2.2 AA, touch targets of at least 44px, new chat messages announced to screen readers, full keyboard flow, Soft light and Dark themes as in frame 17.
10. **Layout:** mobile first at 402px, matching the Figma; desktop from 1200px with a sidebar; no horizontal scroll at 320px.

---

## 6. Architecture

![Architecture](visuals/diagram_01_architecture.png)

- **Recommended stack (decision D4):** FastAPI + SQLAlchemy, SQLite for the demo (Postgres-ready), and a DB-backed job worker. The front end is React + Vite + TypeScript, using the Figma tokens above.
- **Single host:** the reference engine runs on the backend host that owns its storage.
- **Secrets:** provider keys (`NVIDIA_API_KEY`, `GEMINI_API_KEY`) live only in the backend environment.

---

## 7. Assessment interface v1 (app-owned, engine-independent)

This is the contract every assessment adapter implements. It is a Python `Protocol` in `app/assessment/port.py`. `TreatmentPlanPort` and `TherapyPort` follow the same pattern (`describe`, `start`, `reply`, `get`, typed errors).

### 7.1 Operations

| Operation | Input | Output | Notes |
|---|---|---|---|
| `describe()` | — | `EngineInfo` | `engine_id`, `engine_version`, `profile`, `mode`, `interface_versions` (includes `"1.0"`), `handoff_schema_version`, `capabilities` (§7.7) |
| `start(req)` | `StartRequest{patient_display_name, age, locale="en"}` | `TurnResult` | Age ≥ 18 (integer), non-empty name |
| `reply(ref, req)` | `ReplyRequest{engine_question_ref, text}` | `TurnResult` | Idempotent for the same question and text; conflict for different text |
| `stop(ref, req)` | `StopRequest{engine_question_ref}` | `TurnResult` (`complete`, `participant_stop`) | Reference adapter submits `"I want to stop here."` and the app records it as kind `stop` |
| `get(ref)` | `EngineSessionRef` | `TurnResult` | Resume after a restart or partial failure |
| `handoff(ref)` | `EngineSessionRef` | `HandoffEnvelope` | Only when complete; validated first |

`reply()` accepts an optional `on_finalizing()` callback, which moves the session to `finalizing`.

### 7.2 Types

```text
TurnResult {
  state:            "awaiting_reply" | "complete"
  engine_question_ref: string | null     # internal ("m0003"); null when complete
  interviewer_text: string               # the only text shown to the patient
  accepted_replies: int
  end_reason:       EndReason | null
  handoff_ready:    bool
}
EndReason = "completed" | "participant_stop" | "question_limit"
          | "no_more_topics" | "no_direction" | "engine_limit"
          (planner_finish→completed, patient_stop→participant_stop, question_budget→question_limit,
           no_eligible_topics→no_more_topics, no_interview_direction→no_direction,
           planner_attempt_budget→engine_limit; raw value kept internally as engine_end_reason)
HandoffEnvelope {
  envelope_version: "1.0"
  assessment_id:    app UUID
  engine:           {engine_id, engine_version, profile, mode}
  schema_version:   "0.3.0"
  payload:          object         # engine handoff, validated against that schema version
  audit:            {passed, checks, problems[]}
  patient_category: string         # §5.5 mapping, app-owned
  created_at
}
```

### 7.3 Identifiers

| ID | Owner | Format | Visible to browser |
|---|---|---|---|
| `assessment_id` | App | UUIDv4 | ✅ |
| `question_id` | App | `q_` + ULID | ✅ |
| `Idempotency-Key` | Client | UUIDv4 per composed reply | ✅ |
| `engine_session_ref`, `engine_question_ref` | Engine | opaque | ❌ (clinicians see `m…` refs only inside evidence quotes) |

### 7.4 Public vs internal fields

| Field | Patient API | Clinician API | Internal only |
|---|:-:|:-:|:-:|
| `assessment_id`, state, questions, own replies, `accepted_replies`, closing text, `patient_category` | ✅ | ✅ | |
| `end_reason` (app enum) | ✅ (friendly wording) | ✅ | |
| Label code, alternatives, evidence, planning context, open questions, next-step preference | ❌ | ✅ | |
| Engine id/version/profile/mode, `engine_end_reason` | ❌ | ✅ metadata | |
| Engine refs, file paths, prompts, model logs, usage, provider names | ❌ | ❌ | ✅ |

### 7.5 Errors (stable codes)

| Code | HTTP | Retryable | Reference engine source |
|---|:-:|:-:|---|
| `INVALID_INPUT` | 422 | no | empty or invalid input |
| `AGE_NOT_ELIGIBLE` | 422 | no | “…18 or older” |
| `OUT_OF_SCOPE_CONTENT` | 422 | no | “outside this fictional study's scope” (the pre-screen subtypes `crisis` / `questionnaire`) |
| `QUESTION_MISMATCH` | 409 | no (refresh) | “Reply to the currently displayed question.” |
| `REPLY_CONFLICT` | 409 | no | “A different reply was already accepted…” |
| `SESSION_COMPLETE` | 409 | no | detected by the app |
| `SESSION_BUSY` | 409 | **yes** | “This session is busy…” |
| `ENGINE_TIMEOUT` | 503 | **yes** | `InteractiveDeadlineExceeded` |
| `PROVIDER_UNAVAILABLE` | 503 | **yes** | `AssessmentProviderUnavailable` |
| `PROVIDER_QUOTA` | 503 | yes | status `quota_limited` |
| `ENGINE_MODE_MISMATCH` | 500 | no | “Use the same live or mock mode…” |
| `ENGINE_FAILED` / `HANDOFF_INVALID` | 500 | no | other failures / schema or audit failure |
| `SESSION_NOT_FOUND` | 404 | no | unknown, or not yours |
| `UNAUTHENTICATED` / `FORBIDDEN` / `RATE_LIMITED` | 401 / 403 / 429 | — | app |

Mapping engine messages to codes happens **only in the adapter**, and the contract tests pin it.

### 7.6 Retries, duplicates, stop, out-of-scope

- **Duplicates.** The same `Idempotency-Key` returns the stored result. The same question and text also returns the same turn. Different text returns `REPLY_CONFLICT`.
- **Automatic retries only.** The worker retries at 2s, 5s and 10s, then keeps retrying with backoff (up to 30s apart) for up to 10 minutes, calling `get()` each time. Meanwhile the patient sees m04 (“reconnecting automatically”). If it still fails, the turn stays queued and is retried automatically the next time the patient opens the assessment. There's no manual retry button.
- **Crash safety.** The reply is committed before the engine call, and `get()` recovers half-written turns.
- **End.** A stop with zero answers still produces a valid handoff (`INSUFFICIENT_INFORMATION`, m07).
- **Out-of-scope content.** The app pre-screen runs first and the engine filter second. Neither sends the text to a model. Rejected text is not stored.

### 7.7 Capabilities (compared on engine switch)

`start`, `reply`, `resume`, `stop` (native | mapped), `out_of_scope_filter`, `finalizing_signal`, `idempotent_reply`, `conflict_detection`, `languages: ["en"]`, `min_age: 18`, `max_followups: 12`, `handoff_schema_versions: ["0.3.0"]`, `end_reasons`, `allowed_labels` (14).

### 7.8 Version compatibility

- Semver: a minor version adds only optional fields; a major version needs a new port and adapter.
- **Pinning.** Each session stores `interface_version`, `engine_id`, `engine_version`, `profile` and `mode` at start. These never change, and the registry routes every call to the pinned engine.
- **Handoff.** Stored with its `schema_version`. Consumers read that version.
- **Migration.** Old engines go to *draining* and retire once they have no in-progress sessions. Forced retirement sets `engine_retired`, and the patient is offered a new assessment. No transcript is replayed into a different engine without separate approval.

### 7.9 Treatment-plan and therapy interfaces v1 (app-owned)

Same principles as the assessment port: app-owned types, one adapter per module, mapping code only in the adapter, pinned engine version per plan or session, and stable error codes (`ENGINE_TIMEOUT`, `PROVIDER_UNAVAILABLE`, `ENGINE_FAILED`, `INVALID_INPUT`, `GATE_BLOCKED`, `SESSION_COMPLETE`).

**`TreatmentPlanPort`**

| Operation | Input | Output |
|---|---|---|
| `describe()` | — | `engine_id`, version, backend (gemini/nvidia/local), capabilities (`citations`, `weekly_timeline`) |
| `check_gate(handoff)` | `HandoffEnvelope` | `{allowed: bool, reasons[]}` (stop reason, label, declined next step) |
| `generate(input)` | handoff + demographics | `PlanResult {sections: {gaps, problem, goal, objectives[{text, interventions[{text, citations}]}], monitoring, safety}, weeks[{n, focus, activity, homework, citations}], references[], raw_text}` (generated with the judge disabled) |

The plan runs as a background job (m09), and the result is stored immutably. Clinician decisions (approve / return + rationale, professional draft) are separate records. The patient can start therapy on the preliminary plan, as in frames 07–08. A plan the clinician **returns** pauses new sessions until a revised plan is approved.

**`TherapyPort`**

| Operation | Input | Output |
|---|---|---|
| `describe()` | — | engine id/version, models, `max_turns`, phases, tools |
| `start(ctx)` | plan, therapy state, previous-session summary, session number | `{session_ref, agenda {goal, objectives[{phase, title}]}, greeting}` |
| `reply(ref, {turn_id, text})` | idempotent on `turn_id` | `{state: awaiting_reply \| complete, text, phase, objective, practice_card?}` |
| `hold(ref)` | — | when the patient leaves, held up to 30 minutes, then `finish` with completed turns |
| `finish(ref)` | — | `{summary {goal, delivered_interventions, homework[], next_topics[]}, state_patch, archive}` |

The adapter keeps the live `TherapySession` in the worker process. After a restart it calls `finish` with the completed turns. The app merges `state_patch` into its own therapy-state tables and never edits the assessment handoff.

---

## 8. Browser API v1

Base `/api/v1`. JSON, cookie session with CSRF, `Idempotency-Key` on state-changing POSTs.

| Area | Endpoints (role) |
|---|---|
| Auth | `POST /auth/signup`, `/auth/login`, `/auth/logout`, `GET /me` (all) · `POST /auth/oauth/{google\|apple}` (D10) |
| Assessment | `POST /assessments` · `GET /assessments` · `GET /assessments/{id}` · `POST /assessments/{id}/replies` → 202 · `POST /assessments/{id}/end` → 202 · `GET /assessments/{id}/results` (patient, own) |
| Safety | `POST /safety/prescreen` (internal to reply calls) · `GET /crisis-resources?country=EG` (public) |
| Plan | `GET /plan` (patient) · `GET/POST /review/patients/{pid}/plan` with `{decision: approve\|return, rationale}` (clinician) |
| Therapy | `POST /therapy/sessions` · `POST /therapy/sessions/{id}/messages` · `POST /therapy/sessions/{id}/end` · `POST /talk` (lower priority) · `POST /therapy/sessions/{id}/feedback` (patient) |
| Check-ins | `POST /checkins` (CORE-10 items) · `GET /progress` (patient) |
| Activities & journal | `GET /activities` · `POST /activities/{id}/complete` · `GET/POST /journal` (patient) |
| Profile | `GET/PATCH /profile` · `GET/PUT /trusted-contact` · `POST /me/export` · `DELETE /me` (patient, clinician) |
| Clinician | `GET /review/queue` · `GET /review/patients` · `GET /review/patients/{pid}` · `GET /review/assessments/{id}` (handoff + transcript) · `POST /review/assessments/{id}/outcome` `{outcome: agree\|amend\|insufficient_evidence, interpretation}` · `POST /review/assessments/{id}/request-info` · `POST /review/patients/{pid}/progress` `{decision: approve\|escalate}` |
| Live updates | `GET /assessments/{id}/events` (SSE) with 3-second polling fallback |

`AssessmentView` (patient):
```json
{
  "assessment_id": "3f1c…",
  "state": "awaiting_reply",
  "question": {"question_id": "q_01JF…", "sequence": 3, "text": "Have you noticed changes in your sleep or energy over the past two weeks?"},
  "messages": [{"speaker": "interviewer", "text": "…"}, {"speaker": "patient", "text": "…"}],
  "accepted_replies": 2,
  "end_reason": null,
  "results": null
}
```

Internal (service token): `GET /internal/v1/handoffs/{assessment_id}` returns the `HandoffEnvelope`. The treatment-plan module must check `stop_reason` and `next_step_preference`. A preference is not consent to treatment.

---

## 9. Storage design

![Data model](visuals/diagram_04_data_model.png)

- **App DB:** holds everything the UI shows, including a copy of messages, so screens never read engine files.
- **Engine storage:** a private, backend-only volume (`ENGINE_STORAGE/<engine_id>/<version>/<profile>-<mode>/`). It holds full prompts and logs and is never web-served.
- **Immutable records:** handoffs are immutable. Clinician outcomes, plan decisions and notes are separate, append-only records.
- **Retention:** default 180 days (D5). Delete-account (frame 17) removes DB rows and engine folders together.

![States](visuals/diagram_03_session_states.png)

![Sequence](visuals/diagram_02_reply_turn_sequence.png)

---

## 10. Replacing the engine

![Engine swap](visuals/diagram_05_engine_swap.png)

1. **New package before the build:** inspect it, write its adapter, and if it passes the 18 contract tests and matches §7.7, build on it directly. The reference adapter stays for the offline demo.
2. **New package after the build:** the reference engine stays behind `ReferenceV7Adapter` and the new one gets `ReplacementAdapter`. The same tests run against it.
3. **Capability diff:** any change to an approved capability is shown to you **before** any screen or API change.
4. **Active sessions** stay pinned to their engine (§7.8).

---

## 11. Contract tests (every assessment adapter, offline first)

| # | Test | Pass condition |
|---|---|---|
| CT-01 | describe | Interface `1.0`, schema version, required capabilities |
| CT-02 | start | `awaiting_reply`, text, question ref, 0 replies |
| CT-03 | start validation | Age 17, non-integer age or empty name rejected; no session created |
| CT-04 | reply advances | New question ref; replies +1 |
| CT-05 | duplicate retry | Identical result, also after a new adapter instance |
| CT-06 | conflicting retry | `REPLY_CONFLICT`; state unchanged |
| CT-07 | stale question | `QUESTION_MISMATCH` |
| CT-08 | resume after restart | `get()` on a new instance equals the last result |
| CT-09 | half-written turn | Failure injected mid-turn; `get()` recovers |
| CT-10 | stop at opening | `complete`, `participant_stop`, valid handoff, `INSUFFICIENT_INFORMATION` |
| CT-11 | stop mid-interview | `complete`, `participant_stop`, prior evidence kept |
| CT-12 | completion | `complete`, null ref, handoff ready |
| CT-13 | handoff schema | Validates against the declared schema version |
| CT-14 | handoff grounding | Every quote appears in the cited patient message |
| CT-15 | reply after complete | Rejected; handoff unchanged |
| CT-16 | out-of-scope | `OUT_OF_SCOPE_CONTENT`; no model call; no state change |
| CT-17 | busy & retryable errors | Correct codes, retryable, reply preserved |
| CT-18 | pinning | Mismatch refused; registry routes to the pinned engine |

**Plan and therapy contract tests** (offline fixtures first, then live):

| # | Test | Pass condition |
|---|---|---|
| PT-01 | gate | Patient stop, `NO_DISORDER`, `INSUFFICIENT_INFORMATION` or declined next step: `GATE_BLOCKED`, no plan generated |
| PT-02 | generate + parse | All sections and every week parsed. Unparseable plans fall back to `raw_text` without crashing |
| PT-03 | judge off | The plan is generated with `run_judge=False`; no audit is stored or shown |
| PT-04 | handoff immutability | The handoff hash is unchanged after plan generation |
| TT-01 | start | Agenda has all 4 phases in order; greeting returned |
| TT-02 | reply idempotency | The same `turn_id` gives the same reply, with no double turn |
| TT-03 | finish | Homework, next topics and state patch saved; 0-turn sessions not saved |
| TT-04 | restart | Worker killed mid-session: completed turns saved, patient sees “session saved” |
| TT-05 | memory | Session 2 agenda receives the session-1 summary and homework |
| TT-06 | safety | Crisis wording follows decision D11 and always raises a clinician safety flag |

---

## 12. Acceptance checks

| # | Check |
|---|---|
| AC-01 | Offline demo end to end without API keys: sign up → assessment → results → plan → home → clinician sees the case and records a review |
| AC-02 | All 18 contract tests pass for the reference adapter (both profiles, mock) |
| AC-03 | No browser response contains engine refs (outside clinician quotes), provider or model names, or file paths |
| AC-04 | A patient can't read another patient's data. A clinician can't open unassigned patients. Each case returns 404/403 |
| AC-05 | Double-tapping Send creates one reply. A refresh mid-turn shows the saved answer and the thinking state (m03) |
| AC-06 | Killing the worker mid-turn and restarting resumes the session without data loss |
| AC-07 | Leaving mid-assessment and returning resumes from Home (m02) with nothing lost. “End early” (m05) and typed “can we stop for today” both complete and show results (m07 when there isn't enough information) |
| AC-08 | Crisis wording in any chat or journal opens m06. The text isn't stored or sent, and an audit event is written. CORE-10 item 6 > 0 does the same and raises a clinician safety flag |
| AC-09 | A simulated provider timeout shows m04 (no retry button). The turn completes automatically once the provider recovers, without retyping |
| AC-10 | The patient sees only the §5.5 category plus closing text, never label codes or evidence. Every AI card says provisional / not a diagnosis |
| AC-11 | Clinician assessment review shows label, alternatives, limits, evidence with transcript links (m08), planning context and open questions. Outcomes save |
| AC-12 | Clinician outcomes, plan decisions and notes never change the stored handoff or transcript (hash check) |
| AC-13 | Plan return/approve requires a rationale. The patient's plan shows “Preliminary” until approved |
| AC-14 | All 25 Figma frames are implemented and visually match at 402px. The added states match §5.2–5.3. No horizontal scroll at 320px |
| AC-15 | WCAG 2.2 AA: axe-core shows no serious violations. Keyboard flow works. Soft light and Dark themes both work |
| AC-16 | No product name or “Sage” appears in the UI, page titles or new identifiers |
| AC-17 | Provider keys exist only in the backend environment. Engine storage isn't reachable over HTTP |
| AC-18 | Full journey offline: assessment → m09 → plan (07, m10) → session (m11–m13) → feedback and CORE-10 → home shows the practice (m15) → progress timeline updates (m16) → clinician sees the full plan (m18) and session detail (m19) |
| AC-19 | The navigation bar is visibly distinct from the page on every screen (mobile tab bar and desktop sidebar) |
| AC-20 | PT-01…04 and TT-01…06 pass against the fixture adapters, and against live adapters when keys are provided |

---

## 13. Build plan and demo scope (decision D6)

| Option | What's fully working | Build time (estimate) |
|---|---|---|
| **A · Assessment-focused demo** | Frames 01–06 and 18–22 plus m01–m08, fully working with the real assessment package. Plan, therapy and progress screens are clickable with **seeded data from a recorded real plan and session**, but they don't save. | **≈ 4–5 hours** |
| **B · Full journey demo** | Everything in A, plus the plan and therapy screens working through their ports: **offline fixture adapters** for a reliable demo, **live integrated modules** when keys are set. Also clinician approve/return, CORE-10 with the safety rule, homework on Home, progress, activities from the library, journal and profile | **≈ 12–16 hours** (up from 9–12 because the live plan and therapy integration adds heavy dependencies, background jobs and session handling) |

Order of work: backend skeleton and auth → assessment port, adapter and tests → turn worker → patient assessment screens → clinician screens → (B) plan port + fixture → therapy port + fixture → live adapters → progress, activities, journal → acceptance checks.

---

## 14. Open decisions (my recommendation first)

| # | Decision | Recommendation |
|---|---|---|
| D1 | Patient-facing result categories (§5.5) | Use the §5.5 mapping, with a clinical owner signing off the wording |
| D2 | Default engine profile for live sessions | NVIDIA Nemotron (README default). Gemini registered too. The demo runs offline |
| D3 | How patients join | Open sign-up as in frames 01–03 (the Figma replaces R1's invite-link idea). Clinicians are created by the admin seed |
| D4 | Stack | FastAPI + SQLite/Postgres + React/Vite |
| D5 | Data retention | 180 days |
| D6 | Demo scope | **A** for a fast, reliable graduation demo. **B** if the therapy and progress features must actually work |
| D7 | Crisis numbers | From frame 18: Egypt ambulance 123, mental-health hotline 16328. **Someone should confirm both before the demo** |
| D8 | Researcher / admin screens (not in the Figma) | No screens: admin via seed script, evaluation via the engine's CLI |
| D9 | Plan and therapy in the demo | Offline fixture adapters by default (reliable on the day). Switch to the live integrated modules with NVIDIA + Google keys for a live showcase |
| D10 | “Continue with Google / Apple” (frame 01) | Show both buttons but disable them in the demo (“Coming soon”). Email sign-in works. Real OAuth needs client IDs from the team |
| D11 | Crisis wording **inside therapy** (the assessment hard-blocks it; the therapist module is designed to respond) | Show the Crisis support sheet immediately **and** let the therapist respond with its safety guidance, raise a clinician safety flag, and note it in the session. The alternative is to block like the assessment |
| D12 | “Talk it through” between sessions | **Decided:** keep it (m17), lower priority, built last. It needs a light between-session mode, because the current therapy code only runs planned sessions |
| D13 | Session length display (frame 11 shows a 40-minute timer; sessions are agenda-based, up to 50 turns) | Agenda stepper (m12), with “about 30–40 minutes” as guidance text only |
| D14 | The generated plan mentions PHQ-9 targets, but the app's check-in is CORE-10 (frame 13) | Keep CORE-10 in the app and show questionnaire references only to clinicians. Ask the treatment-module team whether the plan should mention CORE-10 |

---

## 15. Files in this revision

```
docs/README.txt                         ← what each file is for
docs/APP_APPROVAL_SPEC.md               ← this document
docs/visuals/figma/01…25_*.png          ← the 25 Figma frames (design of record, exported locally)
docs/visuals/added/m01…m08_*.png        ← added mobile states (Figma style)
docs/visuals/added/m09…m19_*.png        ← plan, therapy, progress and clinician screens (R3, revised R4)
docs/visuals/added/d01…d04_*.png        ← added desktop layouts
docs/visuals/diagram_01…05_*.png        ← architecture, reply turn, states, data model, engine swap
docs/visuals/src/mockups.html, diagrams.html   ← editable sources (#g01…#g08, #d01…#d04, #arch, #seq, #state, #erd, #swap)
```

## 16. Revision log

| Revision | Date | Change |
|---|---|---|
| R1-20261208 | 2026-12-08 | First blueprint from the reference ZIP and a low-res Figma thumbnail (provisional visuals) |
| R2-20261208 | 2026-12-08 | Rebuilt from the local Figma export: 25 frames as design of record, 12 added states and desktop layouts in the Figma style, patient/clinician roles, feature-source split, result-category mapping, CORE-10 safety rule, care tables, scope options A/B, decisions D8–D10 |
| R4-20261208 | 2026-12-08 | Owner feedback: m10 rebuilt from the real plan structure; plan judge and its screens removed; Talk it through kept as lower priority; distinct navigation bar colour; no manual retry in the assessment; labelled progress timeline; Save & Pause replaced with autosave + End early |
| R3-20261208 | 2026-12-08 | Read the older integrated treatment and therapy code: real plan and therapy modules behind `TreatmentPlanPort`/`TherapyPort`, 10 journey screens (m09–m18), plan audit gate, session agenda, homework loop, library-based activities, plan and therapy contract tests, AC-18–20, updated estimates, decisions D11–D13 |
