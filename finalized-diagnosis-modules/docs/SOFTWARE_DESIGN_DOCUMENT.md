# hawen: Software Design Document (SDD) and Engineering Dossier

| | |
|---|---|
| **Product** | hawen: a mental-health support web app for fictional adult interviews |
| **Version** | 1.0.0 (demo release, December 2026) |
| **Status** | Built and verified, including live runs of all three modules (see §11.4) |
| **Audience** | Project team, supervisors and examiners, future maintainers, anyone replacing one of the three AI modules |
| **Related files** | `API_CONTRACT.md` (endpoint shapes), `INTEGRATION_PREFLIGHT.md` (module verification), `IMPLEMENTATION_STATUS.md` (pages), `RESUME.md` (how to continue), `DEMO_SCRIPT.md`, `DEPLOYMENT.md` |

> **Safety statement.** hawen is a research and teaching prototype. It uses fictional adults and AI models that can be wrong. It is not a medical device, gives no diagnosis, does not replace professional care, and is not approved for real patients. Every AI result is labelled provisional and every plan is reviewed by a clinician before it is final.

---

## 1. Introduction

### 1.1 Purpose
This document explains what hawen does, why it is built the way it is, how it was verified, and how to operate and extend it. It follows the structure engineers use on real projects: requirements, use cases, architecture with decision records, detailed design (UML, ERD), security and privacy, test strategy and results, operations, risk and project-management artifacts, and a bill of materials.

### 1.2 Scope
hawen wraps **three AI modules** from the graduation project's integrated package (`Mental-Health-Support-Agentic-System-main (4).zip`) in a web application with two roles:

| # | Module | What it does | Where in the code |
|---|---|---|---|
| 1 | **Assessment & diagnosis** | A semi-structured interview that ends with a provisional label, evidence quotes and open questions (a "handoff") | `engine/Assessment_Diagnosis_Integration` (`GeminiAssessmentService`) |
| 2 | **Treatment planning** | Retrieves care-guideline passages from `NICE_Guidelines.pdf` and drafts a provisional psychotherapy plan with a week-by-week timeline | `engine/integration/treatment_runner.py` |
| 3 | **Therapy** | Plans and runs one agenda-based therapy session at a time using a CBT / behavioural-activation / interpersonal library, then records homework and next-session topics | `engine/integration/therapy_runner.py` (`TherapySession`) |

The web application adds sign-in, saved progress, the patient screens, the clinician review screens, safety handling and the supporting care features (check-ins, progress, activities, journal, profile).

### 1.3 Definitions
| Term | Meaning |
|---|---|
| Handoff | The assessment module's structured result (schema 0.3.0): label, alternatives, evidence quotes tied to message IDs, planning context, open questions |
| Gate | Rule that stops a plan being generated: patient ended early, label is `NO_DISORDER` or `INSUFFICIENT_INFORMATION`, or the patient declined next steps |
| Port / adapter | App-owned interface for a module / the only code that knows the module's real classes |
| Fixture | A stand-in for a provider call (provider fixture) or for a whole module (module fixture) used when no API keys are present |
| CORE-10 | A 10-item, 0–4 psychological-distress questionnaire used for the weekly check-in |
| Roadmap | The patient's progress screen: a road drawn as a line graph, one point per plan week |
| Reconnect | The app's automatic wait-and-retry when an AI provider is slow or rate-limited |

### 1.4 References
Figma export `Untitled-1.pdf` (25 frames, design of record); the Phase 1 specification `APP_APPROVAL_SPEC.md` (revision R4); the engine documentation in `engine/*/README.md`; NICE guideline PDF in `engine/Treatment Planning/`.

---

## 2. Product overview

### 2.1 Users and goals
| Actor | Goal |
|---|---|
| **Patient** (fictional adult, 18+) | Complete an assessment, see a gentle result, follow a plan, hold therapy sessions, track progress, find support quickly |
| **Clinician** | Review AI findings with their evidence, decide on the plan, follow progress, see safety flags |
| **AI modules** (system actors) | Interview, draft plan, run sessions |
| **Operator** (not a screen in this release) | Start the app, supply keys, back up data, read logs |

### 2.2 Assumptions and constraints
- English interface and English AI prompts; Arabic text is stored and displayed correctly, and Arabic crisis wording is detected, but the AI modules are only validated for English.
- One application process: live therapy sessions are held in memory and the assessment engine uses file locks (see ADR-009).
- AI providers are external and rate-limited. The Google key used for the demo was on a free tier (15 requests per minute per model), so slow turns are expected and handled.
- Product name is **hawen**. The product name "Sage" appears nowhere in the user interface or new code (engine identifiers that already existed were left unchanged).

### 2.3 Out of scope
Real-patient care, crisis response beyond showing resources and alerting a clinician, speech and video, Arabic clinical evaluation, payments, multi-tenant administration, a separate admin or researcher interface.

---

## 3. Roles, responsibilities and team practices

### 3.1 Application roles
| Role | Can | Cannot |
|---|---|---|
| Patient | use own assessment, plan (patient view), sessions, practices, check-ins, journal, profile; export and delete own data | see other patients, clinician views, raw labels, scores or diagnosis codes |
| Clinician | see assigned patients; review assessment evidence; record outcomes; approve or return plans (rationale required); see progress, scores, flags; escalate | edit the AI handoff, transcript or generated plan; see unassigned patients |
| Anonymous | sign up, sign in, read the crisis resources and health status | everything else |

The full endpoint-by-role matrix is generated from the code in §8.1.

### 3.2 Project roles (RACI template for a real team)
| Activity | Product owner | Clinical reviewer | Backend | Frontend | AI-module owners | QA | Ops |
|---|---|---|---|---|---|---|---|
| Requirements and acceptance | A | C | C | C | C | R | I |
| Patient-facing wording and result categories | C | **A/R** | I | R | C | I | I |
| Module contracts and adapters | C | I | **A/R** | I | **R** | C | I |
| UI build | C | C | I | **A/R** | I | C | I |
| Tests and release sign-off | A | C | R | R | C | **R** | C |
| Keys, deployment, backups | I | I | C | I | I | I | **A/R** |

(R = does the work, A = accountable, C = consulted, I = informed.)

### 2.4 Engineering practices applied
Contract-first design (module ports and the API contract were written before the code that implements them); small adapters that isolate vendor code; every defect found by a test got a regression test; idempotent background jobs so a crash can be repaired by re-running; configuration by environment, secrets never in the repository; documentation kept next to the code and regenerated where possible (permissions table, test counts).

---

## 4. Requirements

### 4.1 Functional requirements
Priority uses MoSCoW (M = must, S = should, C = could). "Verified by" names the main test.

| ID | Requirement | Pri | Verified by |
|---|---|---|---|
| FR-01 | A visitor can create an account (name, email, password, age 18 or over) and sign in and out | M | `test_edge_auth`, e2e |
| FR-02 | A patient can run the assessment interview one question at a time; every answer is saved immediately | M | `test_journey`, `test_contract_assessment`, e2e, live |
| FR-03 | The patient can leave and resume; they can end early, which completes the assessment | M | `test_edge_flows`, `smoke_restart`, e2e |
| FR-04 | The patient sees a gentle, provisional result and the "not a confirmed diagnosis" notice; never raw labels or evidence | M | `test_journey`, e2e |
| FR-05 | After a completed assessment the clinical gate decides whether a plan is generated automatically | M | `test_real_modules` (gate parity), `test_pipeline_orchestration` |
| FR-06 | The plan module generates a provisional plan with goal, objectives, interventions and a weekly timeline; the patient view hides codes, citations, questionnaire names and clinician notes | M | `test_real_modules`, live |
| FR-07 | A patient can run therapy sessions in order (session N uses the plan's week N); sessions have an agenda and end with a summary, homework and next-session topics | M | `test_edge_flows`, e2e, live |
| FR-08 | Homework becomes "this week's practice" on Home and can be ticked off | M | `test_journey`, `test_p1` |
| FR-09 | A clinician sees a queue of assigned patients' assessments and plans | M | `test_journey`, e2e |
| FR-10 | A clinician reviews the assessment with evidence quotes tied to transcript messages and records Agree / Amend / Insufficient evidence | M | `test_journey`, e2e |
| FR-11 | A clinician approves or returns a plan; a rationale is mandatory; a returned plan pauses new sessions | M | `test_edge_flows` |
| FR-12 | A clinician sees a session's goal, agenda, recorded updates and transcript | M | `test_journey`, e2e |
| FR-13 | Crisis wording is stopped before reaching a model (assessment), is flagged for a clinician, and the patient sees crisis resources (Egypt: 123, 16328) | M | `test_edge_flows`, e2e |
| FR-14 | Crisis Help is one tap away on every patient page, including the patient's trusted person | M | e2e |
| FR-15 | Weekly CORE-10 check-in; item 6 above zero opens crisis support and flags the clinician; the patient never sees a score | S | `test_p1` |
| FR-16 | Session feedback (1–5 and a note) | S | `test_p1` |
| FR-17 | Progress roadmap: a line graph of weekly check-ins with milestone pins from the plan's phases | S | `test_p1`, e2e |
| FR-18 | Activities library (6 categories, 52 explainer cards, guided practices) | S | `test_p1` |
| FR-19 | Journal (create, read, delete; private) | C | `test_p1` |
| FR-20 | Profile: preferences, dark theme, notifications, quiet hours, trusted person | S | `test_p1` |
| FR-21 | Patient can export all their data and delete their account and data | S | `test_p1` |
| FR-22 | Clinician progress view (scores, feedback, engagement, flags) with Approve / Escalate | S | `test_p1` |
| FR-23 | "Talk it through": simple scripted support between sessions, clearly not the therapy AI | C | `test_p1` |
| FR-24 | When a provider is slow or rate-limited the app keeps trying by itself and tells the patient; no work is lost | M | `test_edge_flows`, live |
| FR-25 | After an app restart everything saved is still there and unfinished work resumes | M | `smoke_restart`, `test_recovery`, e2e |

### 4.2 Non-functional requirements
| ID | Requirement | Target | Evidence |
|---|---|---|---|
| NFR-01 Security | OWASP-style basics: hashed passwords, HttpOnly cookies, CSRF header, role and ownership checks, input limits, rate-limited login | no cross-patient access | `test_edge_auth` (59 cases) |
| NFR-02 Privacy | Data export and deletion; crisis wording never stored in flags; secrets only in the environment | deletion removes every table's rows | `test_p1` |
| NFR-03 Reliability | Idempotent replies and jobs; atomic check-and-insert; recovery after a crash | no duplicate messages under concurrency | `test_edge_flows`, `test_recovery` |
| NFR-04 Performance | Interactive screens respond within 200 ms (excluding AI time); AI turns show a "thinking" state | measured in §11.4 | live journey |
| NFR-05 Accessibility | Labelled inputs, 44 px targets, focus rings, live regions for chat, colour is never the only cue | WCAG 2.2 AA intent | design rules; e2e visual checks |
| NFR-06 Compatibility | Mobile first (402 px) and desktop (≥1100 px); current Chrome | verified in Chrome | e2e screenshots |
| NFR-07 Maintainability | Engine code unmodified; one adapter per module; contract tests per adapter | swap an engine by writing one adapter | `test_contract_assessment` |
| NFR-08 Observability | Audit table, job table with errors, health endpoint naming missing keys | operator can see what failed | §10.4 |
| NFR-09 Honesty | Every AI output labelled provisional; fixtures clearly named; unverified claims listed | no silent fakes | `INTEGRATION_PREFLIGHT.md` |

---

## 5. Use cases

```mermaid
flowchart LR
  P([Patient]) --> UC1(Sign up / sign in)
  P --> UC2(Take the assessment)
  P --> UC3(See results)
  P --> UC4(View treatment plan)
  P --> UC5(Hold a therapy session)
  P --> UC6(Do practices and activities)
  P --> UC7(Weekly check-in and progress)
  P --> UC8(Journal and Talk it through)
  P --> UC9(Manage profile, export or delete data)
  P --> UC10(Get crisis help)
  C([Clinician]) --> UC11(Review queue and safety flags)
  C --> UC12(Review assessment evidence)
  C --> UC13(Approve or return plan)
  C --> UC14(Review sessions and progress)
  UC2 -.->|uses| M1[[Assessment module]]
  UC4 -.->|uses| M2[[Treatment module]]
  UC5 -.->|uses| M3[[Therapy module]]
```

| ID | Use case | Main flow | Alternative and exception flows |
|---|---|---|---|
| UC-02 | Take the assessment | Patient starts; module asks a question; patient answers; repeat until the module has enough or the patient ends; results shown | Crisis wording → safety screen, text not sent; provider slow → "Still working on it" and automatic retry; patient leaves → resume from Home; end early → "Not enough to go on yet" and no plan |
| UC-04 | View treatment plan | Completed assessment passes the gate → plan generated in the background → patient opens goal, objectives, session-by-session list | Gate blocks → no plan, clinician still sees the case; generation fails → plan marked failed, can be regenerated; clinician returns plan → sessions paused until a revised plan is approved |
| UC-05 | Hold a therapy session | Patient starts; module plans the agenda ("Settling in"); chat with step labels; session ends; summary and homework; feedback and check-in offered | Crisis wording → crisis help shown, therapist replies safely, clinician flagged; app restarts mid-session (live) → session closed with saved turns; ended before speaking → does not use up a planned session |
| UC-12 | Review assessment evidence | Clinician opens a case; reads provisional label, alternatives, limits; taps an evidence reference to highlight the transcript message; records outcome | Outcome without interpretation allowed; request more information |
| UC-13 | Approve or return plan | Clinician reads the full plan; writes a rationale; approves or returns | Empty rationale refused; decision can change later |

---

## 6. Architecture

### 6.1 Principles
1. **App owns the contracts.** The browser API, the database and the UI depend on app-owned ports, never on engine classes, model names or file layouts.
2. **One adapter per module.** Only `backend/app/adapters/*` imports engine code.
3. **Save first, think later.** Replies are written to the database before any engine call; AI work runs in background jobs.
4. **Everything restartable.** Jobs are rows; handlers are idempotent; recovery re-runs unfinished jobs.
5. **Fail visibly and calmly.** Slow providers show a reconnect state; permanent failures show a plain message, never a stack trace.
6. **No silent fakes.** Fixtures are named, switchable per module, and listed in the verification record.

### 6.2 System context
```mermaid
flowchart LR
  patient([Patient browser]) -->|HTTPS JSON, cookie| hawen[hawen app]
  clinician([Clinician browser]) -->|HTTPS JSON, cookie| hawen
  hawen -->|Gemini API| google[(Google: Gemini, Gemma)]
  hawen -->|NIM API| nvidia[(NVIDIA: Nemotron)]
  hawen -->|first run only| hf[(Hugging Face: MiniLM model)]
  operator([Operator]) -->|.env, run.sh| hawen
```

### 6.3 Containers and components
```mermaid
flowchart TB
  subgraph Browser
    SPA["React SPA (Vite build)"]
  end
  subgraph Process["One Python process (FastAPI + uvicorn)"]
    API["main.py: routes, auth, CSRF guard, rate limit"]
    SVC["Services: assessment, plan, therapy, care, review"]
    JOB["core.py: job runner, reconnect, recovery"]
    PORT["ports.py: AssessmentPort, TreatmentPort, TherapyPort"]
    SAFE["safety.py: crisis gate (EN + AR)"]
    DB[("SQLite WAL: data/hawen.sqlite3")]
  end
  subgraph ADP["adapters/"]
    A1["assessment.py"]
    A2["treatment.py"]
    A3["therapy.py"]
  end
  subgraph ENG["engine/ (vendored, unmodified)"]
    E1["assessment_component"]
    E2["integration.treatment_runner + NICE PDF + Chroma"]
    E3["integration.therapy_runner + therapy libraries"]
  end
  SPA --> API --> SVC --> DB
  SVC --> SAFE
  SVC --> JOB --> PORT
  PORT --> A1 --> E1
  PORT --> A2 --> E2
  PORT --> A3 --> E3
```

### 6.4 Deployment view (demo and suggested hosting)
```mermaid
flowchart LR
  subgraph Laptop_or_VM
    run["./run.sh"] --> uv["uvicorn: API + static UI :8000"]
    uv --> sqlite[("data/ (SQLite + engine session files)")]
    uv --> chroma[("engine/integration/.chroma_nice (guideline index)")]
  end
  uv -->|keys from .env| providers[(AI providers)]
```
Hosting notes: a reverse proxy for HTTPS, `HAWEN_SECURE_COOKIES=1`, a persistent backed-up volume for `data/`, exactly one instance (ADR-009).

### 6.5 Architecture decision records
| ADR | Decision | Reason | Consequence |
|---|---|---|---|
| 001 | Ports and adapters around each AI module | The newer module versions will replace the current ones | One adapter plus the same contract tests per replacement |
| 002 | FastAPI + pydantic | Typed validation, automatic OpenAPI at `/api/docs`, easy to test with `TestClient` | Python version tied to the engine's ML stack |
| 003 | SQLite in WAL mode | Zero-ops, adequate for a demo, transactional, partial unique indexes | Single host; swap to Postgres behind `db.py` for scale |
| 004 | Polling every 1.5 s instead of SSE/WebSockets | Simple, proxy-friendly, restart-safe | Slightly more requests; fine at demo scale |
| 005 | In-process thread pool with a persisted `jobs` table | No broker needed; crash recovery by re-running rows | Not horizontally scalable (ADR-009) |
| 006 | Scripted stand-ins ("fixtures") per module | Build and test without keys; reliable backup for demos | Must be labelled; live checks remain mandatory |
| 007 | Plan text is parsed into structure, raw text kept | The module returns text, not JSON | Parser hardened against format drift; one automatic regeneration if the timeline is missing |
| 008 | Patient never sees scores, labels, codes or citations | Safety and tone | Separate patient and clinician views of the same plan |
| 009 | Single instance | Live therapy sessions live in memory; assessment engine uses file locks | Documented; hosting must not scale out |
| 010 | Cookie sessions with a custom CSRF header, scrypt passwords | No tokens in JavaScript; stdlib crypto | Same-origin deployment assumed |
| 011 | Strict fast-model profile with automatic fallback after one failed attempt | At temperature 0 a rejected turn (for example a repeated question) fails identically on every retry; live testing showed turns stuck for minutes | The engine's stronger model answers that session's turns from then on |
| 012 | Keyword gate for crisis wording (English and Arabic), always with a clinician flag | Cheap first line that works offline | Known limit: keyword based; negated or incidental use is also held back (safe side) |

---

## 7. Detailed design

### 7.1 Class diagram: ports, adapters, services
```mermaid
classDiagram
  direction LR
  class EngineError { +code +message +retryable }
  class TurnResult { +state +text +engine_question_ref +accepted_replies +end_reason +handoff }
  class AssessmentPort { <<interface>> +start() +reply() +stop() +get() }
  class TreatmentPort { <<interface>> +generate(record) }
  class TherapyPort { <<interface>> +start() +reply() +finish() +alive() }
  class EngineAssessment { +FALLBACK_AFTER +service +relaxed service }
  class FixtureAssessment
  class EngineTreatment
  class FixtureTreatment
  class EngineTherapy { +sessions in memory }
  class FixtureTherapy
  AssessmentPort <|.. EngineAssessment
  AssessmentPort <|.. FixtureAssessment
  TreatmentPort <|.. EngineTreatment
  TreatmentPort <|.. FixtureTreatment
  TherapyPort <|.. EngineTherapy
  TherapyPort <|.. FixtureTherapy
  EngineAssessment --> GeminiAssessmentService
  EngineTreatment --> generate_treatment_plan
  EngineTherapy --> TherapySession
  class assessment_service { +start() +submit() +end() +view() +after_complete() }
  class plan_service { +create() +patient_view() +clinician_view() +decide() }
  class therapy_service { +start() +reply() +end() +finish() +interrupt() }
  class care_service { +submit_checkin() +progress() +activities +journal +profile +export +delete }
  class review_service { +queue() +assessment() +plan_decision() +session() }
  class core { +adapter() +patient_record() +clinical_gate() +enqueue() +recover_jobs() +with_reconnect() }
  class plan_text { +parse() +patient_view() }
  class safety { +is_crisis() +is_out_of_scope() }
  assessment_service ..> AssessmentPort
  plan_service ..> TreatmentPort
  therapy_service ..> TherapyPort
  assessment_service ..> core
  plan_service ..> plan_text
  therapy_service ..> plan_text
  care_service ..> safety
  assessment_service ..> safety
  core ..> EngineError
```

### 7.2 Class diagram: domain objects
```mermaid
classDiagram
  direction LR
  class User { id role name email password_hash age }
  class Assessment { id engine_mode engine_ref state end_reason handoff outcome }
  class AssessmentMessage { seq speaker kind text question_id }
  class Plan { id status raw_text decision rationale }
  class TherapySession { id number state agenda summary archive }
  class TherapyMessage { seq speaker text turn_id meta }
  class TherapyState { goals symptoms coping homework CBT BA IPT }
  class Practice { text done from_session }
  class CheckIn { week answers total level }
  class SafetyFlag { source detail handled }
  class JournalEntry { title body tag }
  User "1" --> "0..*" Assessment
  Assessment "1" --> "1..*" AssessmentMessage
  Assessment "1" --> "0..1" Plan
  Plan "1" --> "0..*" TherapySession
  TherapySession "1" --> "1..*" TherapyMessage
  User "1" --> "1" TherapyState
  TherapySession "1" --> "0..*" Practice
  User "1" --> "0..*" CheckIn
  User "1" --> "0..*" SafetyFlag
  User "1" --> "0..*" JournalEntry
```

### 7.3 Class diagram: frontend
```mermaid
classDiagram
  direction LR
  class App { routes, role guard }
  class AuthProvider { user, login(), logout() }
  class Shell { tab bar / sidebar, Crisis Help }
  class Chat { messages, composer, idempotency key }
  class CrisisSheet
  class api { typed functions per endpoint }
  class usePoll { interval while processing }
  class useLoad { data, error, reload }
  class Roadmap { line graph, pins }
  class PatientPages { Home Assessment Results Plan Therapy TherapySession Feedback Checkin Progress Activities Journal Talk Profile Crisis }
  class ClinicianPages { Queue Patients Case AssessmentReview PlanReview SessionDetail ProgressReview }
  App --> AuthProvider
  App --> Shell
  PatientPages --> Chat
  PatientPages --> CrisisSheet
  PatientPages --> Roadmap
  PatientPages --> api
  ClinicianPages --> api
  PatientPages --> usePoll
  PatientPages --> useLoad
```

### 7.4 Sequence: assessment turn, with reconnect
```mermaid
sequenceDiagram
  participant B as Browser
  participant A as API
  participant D as SQLite
  participant J as Job runner
  participant X as Adapter and engine
  B->>A: POST replies (question_id, text, key)
  A->>A: auth, ownership, crisis gate
  A->>D: one transaction: check, save reply, state processing
  A-->>B: 202 (processing)
  A->>J: enqueue assessment_turn
  J->>X: reply(ref, qref, text)
  alt slow, rate-limited or dead-end
    X-->>J: retryable EngineError
    J->>D: reconnecting = 1
    J->>X: same call again after 2s, 5s, 10s, 20s, 30s
    Note over X: after 2 failures the adapter uses the fallback service
  end
  X-->>J: TurnResult
  J->>D: save question or complete with handoff
  B->>A: GET (poll)
  A-->>B: view
```

### 7.5 Sequence: assessment to plan to therapy
```mermaid
sequenceDiagram
  participant P as Patient
  participant S as Services
  participant G as Clinical gate
  participant T as Treatment module
  participant H as Therapy module
  P->>S: final answer
  S->>S: assessment complete, handoff stored (immutable)
  S->>G: check(handoff)
  alt allowed
    S->>T: generate(record from DB, judge off)
    T-->>S: plan text
    S->>S: parse weeks, store raw and structure
    P->>S: Start session N
    S->>H: start(record, previous summary, week N)
    H-->>S: greeting and agenda
    loop each turn
      P->>S: reply
      S->>H: reply
      H-->>S: therapist text, phase
    end
    S->>H: finish
    H-->>S: state patch, homework, next topics
    S->>S: merge therapy state, create practices
  else blocked
    S-->>P: results only, no plan
  end
```

### 7.6 State machines
```mermaid
stateDiagram-v2
  [*] --> awaiting_reply
  awaiting_reply --> processing: reply or end
  processing --> awaiting_reply: next question
  processing --> complete: interview finished or stopped
  processing --> failed: permanent error
  failed --> [*]
  complete --> [*]
```
```mermaid
stateDiagram-v2
  [*] --> generating
  generating --> ready: plan parsed
  generating --> failed: error or no weekly timeline after one retry
  failed --> generating: regenerate
  ready --> pending
  pending --> approved: clinician approves
  pending --> returned: clinician returns
  returned --> approved: revised and approved
```
```mermaid
stateDiagram-v2
  [*] --> preparing
  preparing --> awaiting_reply: agenda ready
  awaiting_reply --> processing: patient reply
  processing --> awaiting_reply: therapist reply
  processing --> complete: session ends
  awaiting_reply --> processing: end session
  preparing --> failed
  complete --> [*]
```
```mermaid
stateDiagram-v2
  [*] --> raised: crisis wording, CORE-10 item 6, journal, feedback, talk
  raised --> handled: clinician marks handled
```

### 7.7 Activity: the patient journey
```mermaid
flowchart TD
  A[Sign up] --> B[Assessment chat]
  B -->|crisis wording| S[Safety screen, flag clinician]
  S --> B
  B --> R[Results]
  R --> G{Gate allows plan?}
  G -- no --> H[Home: clinician follows up]
  G -- yes --> PL[Plan generated in background]
  PL --> V[Plan and session list]
  V --> T[Therapy session N]
  T --> SUM[Summary and practice]
  SUM --> F[Feedback]
  F --> CI[Weekly check-in]
  CI --> PR[Progress roadmap]
  PR --> T
```

### 7.8 Entity-relationship diagram (as built)
```mermaid
erDiagram
  users ||--o{ auth_sessions : has
  users ||--o| assignments : "assigned to clinician"
  users ||--o{ assessments : takes
  assessments ||--|{ assessment_messages : has
  assessments ||--o{ assessment_replies : "idempotent replies"
  assessments ||--o| plans : "hands off to"
  users ||--o{ plans : owns
  plans ||--o{ therapy_sessions : drives
  therapy_sessions ||--|{ therapy_messages : has
  therapy_sessions ||--o| session_feedback : rated
  users ||--|| therapy_state : keeps
  users ||--o{ practices : homework
  users ||--o{ checkins : weekly
  users ||--o{ safety_flags : raises
  users ||--o{ journal_entries : writes
  users ||--o| user_prefs : sets
  users ||--o| trusted_contacts : names
  users ||--o{ progress_reviews : "reviewed by clinician"
  users ||--o{ activity_logs : completes
  users ||--o{ talk_messages : chats
  users { text id PK text role text email text password_hash int age }
  assessments { text id PK text engine_mode text engine_ref text state text handoff_json text outcome }
  plans { text id PK text status text raw_text text decision text rationale }
  therapy_sessions { text id PK int number text state text agenda_json text summary_json text archive_json }
  jobs { text id PK text kind text ref text status int attempts text error }
  audit { int id PK text actor_id text action text target }
```
Guarantees enforced by the database: one open assessment per patient and one open therapy session per patient (partial unique indexes); one reply per question and one therapy turn per `turn_id` (unique constraints); unique emails.

### 7.9 Data dictionary (main tables)
| Table | Purpose | Notes |
|---|---|---|
| `users` | accounts | scrypt hash; role patient or clinician |
| `assessments`, `assessment_messages`, `assessment_replies` | module 1 state | `engine_mode` and `engine_ref` pin and locate the engine session; `handoff_json` is written once and never edited |
| `plans` | module 2 output | `raw_text` kept verbatim; decision columns are separate from the AI output |
| `therapy_sessions`, `therapy_messages` | module 3 state | `summary_json.empty` marks sessions ended before they began (not counted) |
| `therapy_state` | the engine's cross-session record | goals, symptoms, coping, homework, CBT/BA/IPT items |
| `practices` | homework as checklist items | linked to the session that assigned them |
| `checkins`, `session_feedback`, `safety_flags`, `progress_reviews` | care and clinician follow-up | scores stored for clinicians only |
| `jobs`, `audit` | operations | job errors and key actions (never message text) |

### 7.10 Error catalogue
| Code | HTTP | Retryable | Meaning |
|---|:-:|:-:|---|
| `UNAUTHENTICATED`, `FORBIDDEN`, `CSRF` | 401, 403 | no | session, role or header problem |
| `INVALID_INPUT`, `AGE_NOT_ELIGIBLE`, `WEAK_PASSWORD`, `OUT_OF_SCOPE_CONTENT` | 422 | no | rejected input (crisis or questionnaire wording is held back) |
| `QUESTION_MISMATCH`, `REPLY_CONFLICT`, `SESSION_COMPLETE`, `SESSION_ACTIVE`, `ASSESSMENT_EXISTS`, `PLAN_EXISTS`, `EMAIL_TAKEN` | 409 | no | state conflicts |
| `SESSION_NOT_FOUND`, `NONE` | 404 | no | missing or not yours |
| `PLAN_NOT_READY`, `GATE_BLOCKED` | 403 | no | plan not available |
| `RATE_LIMITED` | 429 | yes | too many sign-in attempts |
| `MISSING_KEYS` | 503 | no | live mode without a key (names the key) |
| `ENGINE_TIMEOUT`, `PROVIDER_UNAVAILABLE`, `PROVIDER_QUOTA` | 503 | **yes** | handled automatically by the job runner, shown as "Still working on it" |
| `PROVIDER_QUOTA_DAILY` | 503 | no | the provider's daily limit: the assessment pauses with the answer saved and resumes when the patient returns; plan and therapy show the message |
| `ENGINE_FAILED`, `HANDOFF_INVALID` | 500 | no | permanent module failure |

### 7.11 Configuration reference
| Variable | Meaning |
|---|---|
| `HAWEN_MODE` | `fixture` or `live` for all modules |
| `HAWEN_ASSESSMENT_MODE` | `live`, `mock` (the engine's offline mock) or `fixture` |
| `HAWEN_TREATMENT_MODE`, `HAWEN_THERAPY_MODE` | `live` or `fixture` |
| `GOOGLE_API_KEY` / `GEMINI_API_KEY` | either name works; the app sets both |
| `NVIDIA_API_KEY` | therapy reasoning, planner, delivery and state agents |
| `HAWEN_DATA`, `PORT` | data directory, port |
| `HAWEN_SECURE_COOKIES` | set to 1 behind HTTPS |
| `HAWEN_RECONNECT_MAX_SECONDS` | how long to keep retrying a slow provider (default 600) |
| `HAWEN_TREATMENT_BACKEND`, `HAWEN_TREATMENT_MODEL` | vendor (`gemini`, `nvidia`, `local`) and model for the plan |
| `HAWEN_THERAPY_NVIDIA_MODEL`, `HAWEN_THERAPY_GEMMA_MODEL`, `HAWEN_ASSESSMENT_INTERVIEW_MODEL`, `HAWEN_ASSESSMENT_REVIEW_MODEL` | model names per agent (see `SWITCHING_PROVIDERS.md`) |
| `HAWEN_FAULTS`, `HAWEN_DELAY_MS`, `HAWEN_BACKOFF_SCALE` | test-only fault and delay injection for the fixtures |

---

## 8. Security, privacy and safety

### 8.1 Permissions matrix (generated from the code)
| Method | Path | Who | Handler |
|---|---|---|---|
| GET | `/api/activities` | Patient | `activities` |
| POST | `/api/activities/{activity_id}/complete` | Patient | `activity_complete` |
| GET | `/api/activities/{key}` | Patient | `activity_category` |
| POST | `/api/assessments` | Patient | `assessments_start` |
| GET | `/api/assessments/current` | Patient | `assessments_current` |
| GET | `/api/assessments/{aid}` | Patient | `assessments_get` |
| POST | `/api/assessments/{aid}/end` | Patient | `assessments_end` |
| POST | `/api/assessments/{aid}/replies` | Patient | `assessments_reply` |
| POST | `/api/auth/login` | Public | `login` |
| POST | `/api/auth/logout` | Public | `logout` |
| POST | `/api/auth/signup` | Public | `signup` |
| POST | `/api/checkins` | Patient | `checkin` |
| GET | `/api/checkins/core10` | Patient | `core10` |
| GET | `/api/crisis` | Public | `crisis` |
| GET | `/api/health` | Public | `health` |
| GET | `/api/home` | Patient | `home` |
| GET | `/api/journal` | Patient | `journal` |
| POST | `/api/journal` | Patient | `journal_add` |
| DELETE | `/api/journal/{eid}` | Patient | `journal_delete` |
| GET | `/api/me` | Any signed-in user | `me` |
| POST | `/api/me/delete` | Patient | `me_delete` |
| POST | `/api/me/export` | Patient | `me_export` |
| GET | `/api/plan` | Patient | `plan_get` |
| POST | `/api/plan/generate` | Patient | `plan_generate` |
| POST | `/api/practices/{practice_id}/toggle` | Patient | `toggle_practice` |
| GET | `/api/profile` | Any signed-in user | `profile` |
| PATCH | `/api/profile` | Any signed-in user | `profile_update` |
| GET | `/api/progress` | Patient | `progress` |
| GET | `/api/review/assessments/{aid}` | Clinician | `r_assessment` |
| POST | `/api/review/assessments/{aid}/outcome` | Clinician | `r_outcome` |
| POST | `/api/review/assessments/{aid}/request-info` | Clinician | `r_request_info` |
| GET | `/api/review/patients` | Clinician | `r_patients` |
| GET | `/api/review/patients/{pid}` | Clinician | `r_case` |
| GET | `/api/review/patients/{pid}/plan` | Clinician | `r_plan` |
| POST | `/api/review/patients/{pid}/plan/decision` | Clinician | `r_plan_decision` |
| GET | `/api/review/patients/{pid}/progress` | Clinician | `r_progress` |
| POST | `/api/review/patients/{pid}/progress/decision` | Clinician | `r_progress_decision` |
| GET | `/api/review/queue` | Clinician | `r_queue` |
| POST | `/api/review/safety/{flag_id}/handled` | Clinician | `r_flag_handled` |
| GET | `/api/review/sessions/{sid}` | Clinician | `r_session` |
| GET | `/api/talk` | Patient | `talk` |
| POST | `/api/talk` | Patient | `talk_send` |
| GET | `/api/therapy` | Patient | `therapy_overview` |
| POST | `/api/therapy/sessions` | Patient | `therapy_start` |
| GET | `/api/therapy/sessions/{sid}` | Patient | `therapy_get` |
| POST | `/api/therapy/sessions/{sid}/end` | Patient | `therapy_end` |
| POST | `/api/therapy/sessions/{sid}/feedback` | Patient | `therapy_feedback` |
| POST | `/api/therapy/sessions/{sid}/replies` | Patient | `therapy_reply` |
| DELETE | `/api/trusted-contact` | Patient | `trusted_contact_clear` |
| PUT | `/api/trusted-contact` | Patient | `trusted_contact_set` |

_50 operations, generated from the running application._

Rules enforced in code: cookie session (`current_user`); role guards (`patient_only`, `clinician_only`); ownership or assignment checks in the services; another user's id answers 404; all non-GET requests need `X-Requested-With: hawen`.

### 8.2 Threat model (STRIDE summary)
| Threat | Example | Control | Test |
|---|---|---|---|
| Spoofing | stolen or forged cookie | random 256-bit token stored only as a hash; logout, expiry, tamper checks | `test_logout_invalidates…`, `test_expired_and_tampered…` |
| Tampering | editing another patient's data by id | ownership checks; 404 on others | `test_patients_cannot_read_or_write_each_others_data` |
| Repudiation | who approved a plan | audit rows for key actions; decisions stored with the clinician id | review tests |
| Information disclosure | patients seeing labels or scores; leaking the diagnosis code | separate patient and clinician views; no `total`/`score` keys in patient JSON | `test_the_patient_never_receives_a_score` |
| Denial of service | password guessing, giant inputs | login rate limit (8 per 10 minutes per email); size limits on every field | `test_login_rate_limit…`, `test_oversized_and_malformed_bodies` |
| Elevation of privilege | patient calls clinician routes | role guards on every route (tested on all 50 operations) | `test_roles_cannot_cross` |
| Injection | SQL, script, template strings in text | parameterised SQL; text stored verbatim and rendered by React (escaped) | `test_hostile_strings…` |
| CSRF | forged cross-site POST | custom header required on every state-changing call | `test_every_state_changing_route_requires_the_csrf_header` |

### 8.3 Privacy and data lifecycle
Data collected: account details, interview and session text, plan, check-ins, journal, preferences. Patient controls: export everything as JSON; delete the account and every row linked to it (tested across 18 tables). Flags never store the patient's words. Engine session folders (full prompts and conversations) are backend-only and are not served. Keys are read from the environment and never logged or returned.

### 8.4 Safety design
1. **Assessment:** crisis or questionnaire wording is stopped before any model call, is not stored, shows crisis resources, and raises a clinician flag.
2. **Therapy:** crisis wording is sent to the therapist (the module is written to respond safely), the screen opens crisis help, the clinician is flagged.
3. **Check-in:** CORE-10 item 6 above zero opens crisis support and flags the clinician.
4. **Journal, feedback, talk:** wording flagged for the clinician; text saved privately.
5. **Always available:** Crisis Help on every patient page, Egypt resources, the patient's trusted person.
6. Limits: a keyword gate cannot understand context or dialect; it is a first line, not a risk assessment. Real use would need a clinical safety case.

---

## 9. Integration of the three modules

| Handoff | From → to | Mapping done by | Verified |
|---|---|---|---|
| 1 → 2 | handoff (schema 0.3.0) → `build_treatment_input` → plan generator | `core.patient_record` + `EngineTreatment` | real guideline retrieval ran in tests; live plan generated |
| Gate | handoff → allow or block | `core.clinical_gate` (equal to the engine's `check_clinical_gate`) | five-case parity test |
| 2 → 3 | plan text → agenda planning and intervention retrieval | `EngineTherapy.start` | tests with provider fixtures; live session ran |
| 3 → state | state patch → `therapy_state`, practices, next-session summary | `therapy_service.finish` | tests; live session |
| Immutability | handoff never edited by modules 2 or 3 | tests compare before and after | yes |

---

## 10. Operations

### 10.1 Environments
| Environment | Mode | Purpose |
|---|---|---|
| Development and CI | fixture | fast, free, deterministic |
| Demo | live (keys in `.env`) | the real AI modules |
| Hosting (suggested) | live behind HTTPS, one instance | supervised demo or pilot |

### 10.2 Build and run
`./run.sh` builds the frontend on first run and starts the app on port 8000. Rebuild the UI with `cd frontend && npm run build`. Details in `DEPLOYMENT.md`.

### 10.3 Suggested CI pipeline
```yaml
name: hawen-ci
on: [push, pull_request]
jobs:
  test:
    runs-on: macos-latest        # the engine's ML stack is installed from requirements; ubuntu works too
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: "3.14" }
      - run: python -m venv .venv && cd engine && ../.venv/bin/python -m pip install -r integration/requirements.txt fastapi "uvicorn[standard]" python-multipart httpx pytest
      - run: cd backend && ../.venv/bin/python -m pytest tests -q
      - uses: actions/setup-node@v4
        with: { node-version: "22" }
      - run: cd frontend && npm ci && npm run build
```
Live tests (`live_*.py`) are run manually with real keys and are not part of CI.

### 10.4 Observability
`GET /api/health` shows modes and which keys are missing (names only). The `jobs` table records every background job with attempts and the last error. The `audit` table records sign-ups, assessment and plan events, decisions, safety flags and deletions (ids only, never text). The engine writes its own per-session logs under `data/engine_sessions/`.

### 10.5 Backup and restore
Stop the app, copy `data/` (the SQLite file plus its `-wal` and `-shm` files and `engine_sessions/`), restart. Restores are copies back. Deleting an account removes its rows but not copies in earlier backups.

### 10.6 Runbook
| Symptom | Likely cause | Action |
|---|---|---|
| Patient sees "Still working on it" for minutes | provider rate limit (free tier is 15 requests per minute per model) or an outage | nothing to do: the app retries for up to 10 minutes; consider a paid key for demos |
| `MISSING_KEYS` | live mode without a key | add the key to `.env`, restart |
| Plan stays "Shaping your plan" > 5 minutes | generator slow or failing | check `jobs` for the error; the plan retries once automatically, then can be regenerated |
| Assessment shows an error after many retries | the live interviewer could not produce a valid turn | start a new assessment; report the engine session id |
| Port already in use | an old server is still running | `pkill -f "uvicorn app.main:app"` |
| Frontend shows an old page | the UI was not rebuilt | `cd frontend && npm run build` |

### 10.7 Release checklist
Tests green (backend, browser); live journey passed with current keys; `npm run build` clean; no "Sage" in the UI; docs updated; version tag; backup of `data/`.

---

## 11. Quality assurance

### 11.1 Strategy
Test pyramid: many fast backend tests (contract, edge, security, concurrency, recovery), a few end-to-end browser tests, and live-provider checks run by hand. Every defect found got a regression test.

### 11.2 Inventory (backend)
| File | Tests | Focus |
|---|--:|---|
| `test_contract_assessment.py` | 31 | assessment adapter contract (CT-01…18 as built), error mapping, fallback switch; run against the app's stand-in **and** the engine's offline mock, and live with keys |
| `test_edge_auth.py` | 59 | sign-up and sign-in rules, Unicode and hostile input, cookie abuse, CSRF on every write route, role separation on every route, cross-patient and cross-clinician access, parallel sign-ups |
| `test_edge_flows.py` | 40 | races (double start, same reply from two tabs), end and reply after end, crisis wording variants, provider failure and recovery, plan decisions, 12-session marathon, empty sessions, restart repair |
| `test_p1.py` | 44 | CORE-10 scoring and validation, progress, feedback, activities, journal, talk, profile, export and delete, clinician progress and safety |
| `test_real_modules.py` | 10 | the real treatment and therapy code with only the providers faked; plan parser on a real generated plan and on format drift |
| `test_pipeline_orchestration.py` | 2 | the engine's own `run_pipeline` through gate branches and `--resume` |
| `test_journey.py`, `test_recovery.py` | 7 | full API journeys and job recovery |
| **Total** | **193** | |

Browser and process tests: `e2e_ui.py` (real Chrome, 30 checks: patient journey through all three modules and the P1 pages, restart, clinician review and approval), `e2e_edge_ui.py` (21 checks: slow provider with no retry button, double-tap, refresh mid-processing, keyboard, Arabic and emoji, 4000-character limit, expired session, role guards, dark theme persistence, 320 px layout), `smoke_restart.py` (9 checks: hard kill and restart of a real server). Live scripts: `live_treatment.py`, `live_therapy.py`, `live_journey.py`.

### 11.3 Defects found by testing and fixed
| # | Defect | Found by | Fix |
|---|---|---|---|
| 1 | Engine's Gemini client reads `GEMINI_API_KEY`; other modules read `GOOGLE_API_KEY` | first live run | the app sets both from whichever is present |
| 2 | Provider quota, 503 and timeout messages were treated as permanent failures | live run | message-based mapping to retryable codes |
| 3 | Passwords with only Arabic letters were rejected (backend and sign-up form) | auth edge tests | Unicode letter and digit checks |
| 4 | Two simultaneous "start" calls created two assessments or two therapy sessions | flow edge tests | per-patient lock plus partial unique indexes |
| 5 | Same reply or turn from two tabs raised a server error | flow edge tests | check and insert in one transaction |
| 6 | Two sign-ups with the same email crashed | race test | integrity error mapped to `EMAIL_TAKEN` |
| 7 | "hurting myself" and Arabic crisis wording slipped past the filter | edge tests | shared bilingual gate (`safety.py`) |
| 8 | A therapy session ended before anything was said used up a planned session | edge tests | such sessions are marked empty and not counted |
| 9 | Numbers accepted as `true` or `"5"` | P1 tests | strict integer types |
| 10 | Rows created in the same second were ordered arbitrarily | P1 tests | microsecond timestamps |
| 11 | Plan parser broke on bold markers, `*` bullets, en-dashes | format-drift tests | tolerant timeline parser |
| 12 | Patient plan showed "(Rationale: …)" and "*Note: …*" clinician text from the live model | live plan | stripped from the patient view |
| 13 | Therapy step labels jumped backwards in the non-sequential module | live therapy | labels only move forward |
| 14 | Results page could read "no plan" in the instant before the plan row existed | e2e | availability decided by the gate, not the row |
| 15 | A crashed job could leave a patient on "processing" forever | design review and test | failure hooks mark the item failed |
| 16 | A live turn that failed deterministically (repeated question rejected by the engine) retried identically forever | live run | after one failed attempt the session uses the engine's stronger fallback model (the log shows `gemini-3.8-flash` producing the valid question) |
| 17 | The engine records a dropped Google connection as a permanent "Assessment failed" although its own message says to retry | live run | the adapter reads the real cause from the session's `status.json`; network, timeout, quota and 5xx causes are retried, real defects are not |
| 18 | The Activities page scrolled sideways on a 320 px phone | browser edge suite | grid columns and tile text constrained |
| 19 | Wrong delete-account password signed the user out (a 401 was read as an expired session) | frontend agent | the client ignores `BAD_CREDENTIALS` for that handler |
| 21 | A provider's daily free-tier limit made the app wait ten minutes and then fail with a vague message | patient report | daily limits are recognised, say so in plain words, pause the assessment with the answer kept, and resume on return |
| 20 | The End button was refused in the instant between a therapist reply appearing and the session reopening | live browser run | reply and state change saved in one transaction; the screen explains if it ever recurs |

### 11.4 Results
Verification run of 9 December 2026 on the final code. Every row below was executed, not assumed.

| Check | What it covers | Mode | Result |
|---|---|---|---|
| Backend test suite (`pytest`) | contract, security, edge, concurrency, recovery, P1, real-module and pipeline tests | stand-ins and provider fixtures | **187 / 187 passed** |
| Browser end-to-end (`e2e_ui.py`) | patient journey through all three modules, feedback, check-in, roadmap, activities, journal, profile and dark theme, restart, end early, clinician review, plan approval, session detail | stand-ins, real Chrome | **30 / 30 passed** |
| Browser edge cases (`e2e_edge_ui.py`) | slow provider with no retry button, double tap, refresh mid-processing, keyboard, Arabic and emoji, input limit, expired session, role guards, theme persistence, 320 px layout | stand-ins with injected faults, real Chrome | **21 / 21 passed** |
| Real restart (`smoke_restart.py`) | server killed with SIGKILL mid-assessment and mid-therapy, then restarted | stand-ins | **9 / 9 passed** |
| Engine's own tests | assessment package (7) and integration seams incl. real guideline-PDF retrieval (30) | provider fixtures inside the package | **37 / 37 passed** |
| Live assessment contract tests | the adapter against Gemini: start, validation, duplicate and conflicting retry, resume, out-of-scope, stop, completion with a schema-valid handoff | **live Gemini** | **13 / 13 passed** (19 min: free-tier waits) |
| Live full journey (`live_journey.py`) | sign-up → real adaptive interview (11 answers, 89 s) → live plan (157 s, 8 weeks) → live therapy session → homework on Home → clinician review (15 evidence quotes each found in its cited message) → plan approval → session detail | **live Gemini, Gemma and Nemotron** | **16 / 16 passed** |
| Live browser run (`e2e_live_ui.py`) | real Chrome on the live data: live plan screen, a second live therapy session through the UI (agenda, replies, summary), feedback and check-in, roadmap, clinician view of live data | **live** | **10 / 10 passed** |

**Live timings observed (free-tier Google key, 15 requests per minute per model):** interview turns 4–14 s (one turn up to 56 s during a rate-limit pause); live plan 134–157 s; therapy session start 10–20 s; therapy turns 5–9 s; first live plan including retrieval index build was slower. Earlier runs before the fallback fix showed single turns stuck for 400 s or more; after the fix the whole 11-answer interview took 89 s.

**What the live runs found and fixed:** key-name mismatch between the modules (defect 1), quota and network errors treated as permanent (2, 17), live-model wording that is for clinicians only reaching the patient plan (12), non-sequential therapy labels (13), a deterministic dead-end in the fast interviewer profile (16), and a rare window in which the End button was refused straight after a therapist reply (fixed by saving the reply and reopening the session in one step).

**Still not verified:** a long run of many live sessions (the 12-session marathon runs on the stand-in only), several patients at once on live providers, an automated accessibility audit, and any real-patient or clinical-safety validation.


### 11.5 Accessibility and usability checks
Design rules (labelled inputs, 44 px targets, focus rings, live regions for chat, a tinted navigation bar distinct from the page, dark theme) were applied across screens and checked in screenshots at 402 px and 1440 px. A full automated accessibility audit (axe) and screen-reader testing were not run and are listed under known limitations.

---

## 12. Project management artifacts

### 12.1 Work breakdown and timeline (what was done, in order)
1. Discovery: read the engine packages, ran their tests, read the Figma export.
2. Phase 1 design and approval: specification, mockups, diagrams, contract tests defined.
3. Preflight: dependency install, module tests, handoff tracing, scripted end-to-end through the real orchestrator.
4. P0 build: backend, adapters, jobs, frontend (21 pages), browser end-to-end.
5. P1 build: check-ins, feedback, progress roadmap, activities, journal, profile, clinician progress, safety layers, talk.
6. Hardening: edge-case and concurrency suites, security tests, defect fixes.
7. Live verification with real keys; documentation and this dossier.

### 12.2 Risk register
| Risk | Likelihood | Impact | Mitigation | Status |
|---|:-:|:-:|---|---|
| Free-tier rate limits slow live turns | high | medium | automatic reconnect with backoff; paid key recommended for demo day | mitigated, residual delay |
| Live interviewer dead-ends on a turn | high | high | fallback to the stronger model after one failure; automatic retries; patient can end early | mitigated; observed repeatedly in live testing, with waits of up to several minutes on the free tier |
| AI output drifts from the plan template | medium | medium | tolerant parser, one automatic regeneration, raw text kept | mitigated |
| Keyword crisis gate misses wording | medium | high | bilingual gate, clinician flags, Crisis Help always visible; documented limit | accepted for a prototype |
| Single-instance design limits hosting | high | low | documented (ADR-009) | accepted |
| Model or API names change | medium | medium | names live in the engine config; adapters isolate them | accepted |
| Real-patient misuse | low | very high | prototype labelling, fictional adults, provisional wording everywhere | accepted with warning |

### 12.3 Definition of done
Requirement implemented; automated test added; defects fixed with a regression test; documentation updated; no brand-name violations; verified in the browser; live path verified or listed as unverified.

### 12.4 Versioning and changes
Semantic versioning. 1.0.0 = P0 plus P1 demo. Phase 1 revisions R1–R4 are recorded in `APP_APPROVAL_SPEC.md`.

### 12.5 Known limitations and roadmap
Not built: Google and Apple sign-in (shown as coming soon), admin and researcher screens, SSE, multi-instance hosting, automated accessibility audit, formal clinical safety case, Arabic clinical validation, push notifications (preferences are stored but nothing is sent). Roadmap: Postgres and a worker for scale, OAuth, notification delivery, replacing the scripted "Talk it through" with a reviewed therapy-adjacent module, clinician safety dashboard.

---

## 13. Technology bill of materials
| Layer | Component | Version | Purpose |
|---|---|---|---|
| Runtime | Python | 3.14.5 | backend and engine |
| Backend | FastAPI / Starlette / uvicorn / pydantic | 0.165.2 / 1.10.0 / 0.56.0 / 2.14.4 | API, validation, server |
| Backend | SQLite (stdlib, WAL) | bundled | storage |
| Engine | jsonschema | 4.26.0 | handoff validation |
| Engine | langchain family (core 1.9.2, google-genai 4.6.0, nvidia-ai-endpoints 1.5.0, chroma 1.2.0, huggingface 1.3.0, community 0.4.2) | see versions | model calls and retrieval plumbing |
| Engine | torch / transformers / sentence-transformers / tokenizers | 2.15.0 / 4.57.6 / 5.1.2 / 0.22.2 | local embeddings (MiniLM) for guideline retrieval |
| Engine | chromadb / pypdf | 1.5.9 / 7.3.1 | vector index and PDF loading |
| Frontend | React / react-dom / react-router-dom | 18.3 / 18.3 / 6.26 | UI |
| Frontend | Vite / TypeScript | 5.4 / 5.5 | build |
| Fonts | Inter and Lora (Google Fonts) | – | typography |
| Test | pytest / httpx / Playwright (system Chrome) | 9.2.0 / 0.29.0 / 1.65.3 | tests |
| Models (live) | `gemini-3.5-flash-lite`, `gemini-3.8-flash` (assessment), `gemma-4-26b-a4b-it` (plan and therapist), `nvidia/nemotron-3.5-lightning-30b-a3b` (therapy agents), `all-MiniLM-L6-v2` (retrieval) | as named in the engine config | the three modules |

Licences of third-party packages and model terms of use were not audited here and must be checked before any distribution.

---

## 14. Requirements-to-test traceability
| Requirement | Components | Tests |
|---|---|---|
| FR-01 | `main.py` auth, `security.py` | `test_edge_auth`, e2e |
| FR-02, 03 | `assessment_service`, `adapters/assessment` | `test_journey`, `test_contract_assessment`, `test_edge_flows`, `smoke_restart`, e2e, live |
| FR-04 | `assessment_service.view`, categories | `test_journey`, e2e |
| FR-05, 06 | `core.clinical_gate`, `plan_service`, `plan_text`, `adapters/treatment` | `test_real_modules`, `test_pipeline_orchestration`, `test_edge_flows`, live |
| FR-07, 08 | `therapy_service`, `adapters/therapy`, `core.save_therapy_state` | `test_edge_flows`, `test_journey`, e2e, live |
| FR-09 to 12 | `review_service` | `test_journey`, `test_edge_flows`, e2e |
| FR-13, 14 | `safety.py`, `care_service.flag`, `CrisisSheet` | `test_edge_flows`, `test_p1`, e2e |
| FR-15 to 23 | `care_service` and the P1 pages | `test_p1` |
| FR-24, 25 | `core.with_reconnect`, `core.recover_jobs` | `test_edge_flows`, `test_recovery`, `smoke_restart`, live |

---

## 15. Glossary
**Adapter**: the only code that knows a module's real classes. **Fixture**: a scripted stand-in used without keys. **Handoff**: the assessment module's structured result. **Gate**: the rule that decides whether a plan is made. **Idempotent**: safe to repeat with the same result. **Provisional**: an AI result a clinician has not confirmed. **Reconnect**: automatic retry when a provider is slow. **Roadmap**: the patient's progress screen.

---

## Appendix A: repository layout
```text
backend/
  app/
    adapters/
      __init__.py
      assessment.py
      therapy.py
      treatment.py
    __init__.py
    assessment_service.py
    care_service.py
    config.py
    core.py
    db.py
    faults.py
    main.py
    plan_service.py
    plan_text.py
    ports.py
    review_service.py
    safety.py
    security.py
    therapy_service.py
  tests/
    fixtures/
    conftest.py
    e2e_edge_ui.py
    e2e_live_ui.py
    e2e_ui.py
    live_journey.py
    live_therapy.py
    live_treatment.py
    smoke_restart.py
    test_contract_assessment.py
    test_edge_auth.py
    test_edge_flows.py
    test_journey.py
    test_p1.py
    test_pipeline_orchestration.py
    test_real_modules.py
    test_recovery.py
docs/
  API_CONTRACT.md
  APP_APPROVAL_SPEC.md
  BUILD_ARCHITECTURE.md
  DEMO_SCRIPT.md
  DEPLOYMENT.md
  IMPLEMENTATION_STATUS.md
  INTEGRATION_PREFLIGHT.md
  README.txt
  RESUME.md
  SOFTWARE_DESIGN_DOCUMENT.html
  SOFTWARE_DESIGN_DOCUMENT.md
  SOFTWARE_DESIGN_DOCUMENT.pdf
  SWITCHING_PROVIDERS.md
  _results.md
  _sdd_template.md
  build_docs.py
engine/
  Assessment_Diagnosis_Integration/
    assessment_component/
      harness/
      prompts/
      __init__.py
      assessment_handoff.schema.json
      calibration.py
      config.json
      coverage.py
      evaluate.py
      gemini_profile.py
      handoff.py
      judge.py
      run.py
      service.py
    examples/
      assessment_handoff.mock.json
      reference.example.json
    fictional_adult_assessment.egg-info/
      PKG-INFO
      SOURCES.txt
      dependency_links.txt
      requires.txt
      top_level.txt
    README.md
    START_HERE.md
    demo.py
    pyproject.toml
    test_fast_conversation.py
    test_integration.py
  Therapy/
    Evaluation Prompts/
    Therapy_system_eval.ipynb
    Therapy_system_non_sequential.ipynb
    Therapy_system_sequential.ipynb
    ba_interventions.json
    cbt_interventions.json
    ipt_interventions.json
    patient_cases_eval.json
    psychoeducation_cards.json
  Treatment Planning/
    NICE_Guidelines.pdf
    Treatment Plan Generator v1.ipynb
    patient_test.json
  integration/
    README.md
    __init__.py
    patient_record.py
    pipeline.py
    requirements.txt
    test_integration_seams.py
    therapy_runner.py
    treatment_runner.py
frontend/
  src/
    components/
      Chat.tsx
      CrisisSheet.tsx
      Shell.tsx
      ui.tsx
    pages/
      Activities.tsx
      Assessment.tsx
      Auth.tsx
      Checkin.tsx
      CrisisPage.tsx
      Feedback.tsx
      Home.tsx
      Journal.tsx
      Misc.tsx
      Plan.tsx
      Profile.tsx
      Progress.tsx
      Results.tsx
      ReviewAssessment.tsx
      ReviewLists.tsx
      ReviewPlan.tsx
      ReviewProgress.tsx
      Talk.tsx
      Therapy.tsx
      TherapySession.tsx
      Welcome.tsx
    App.tsx
    api.ts
    auth.tsx
    hooks.ts
    main.tsx
    styles.css
    theme.ts
    util.ts
  README.md
  index.html
  mock-server.mjs
  package-lock.json
  package.json
  tsconfig.json
  vite.config.ts
.env.example
README.md
run.sh
```

## Appendix B: command cheat sheet
```bash
./run.sh                                                       # start (http://127.0.0.1:8000)
cd backend && ../.venv/bin/python -m pytest tests -q           # backend tests (193)
cd backend && ../.venv/bin/python -u tests/e2e_ui.py           # browser end-to-end
cd backend && ../.venv/bin/python tests/smoke_restart.py       # kill and restart a real server
cd backend && ../.venv/bin/python -u tests/live_journey.py     # full journey with live providers
cd frontend && npm run build                                   # rebuild the UI
```
