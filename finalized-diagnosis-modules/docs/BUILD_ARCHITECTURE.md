# hawen: architecture as built

Everything here describes the code in `backend/` and `engine/`. The Phase 1 pictures in `docs/visuals/diagram_*.png` show the intended design; where the two differ, this file is correct (differences are listed at the end).

## 1. System architecture

```mermaid
flowchart LR
  subgraph Browser
    UI["React + Vite app (frontend/dist)"]
  end
  subgraph App["FastAPI process (backend/app)"]
    API["main.py: routes, auth, CSRF header, RBAC"]
    SVC["assessment_service / plan_service / therapy_service / review_service"]
    JOBS["core.py: job runner (thread pool), reconnect with backoff, recovery on startup"]
    PORTS["ports.py: AssessmentPort, TreatmentPort, TherapyPort, EngineError"]
    DB[("SQLite (WAL): data/hawen.sqlite3")]
  end
  subgraph Adapters["backend/app/adapters (the only code that knows the engine)"]
    A1["assessment.py: EngineAssessment (live | mock) / FixtureAssessment"]
    A2["treatment.py: EngineTreatment (live) / FixtureTreatment"]
    A3["therapy.py: EngineTherapy (live) / FixtureTherapy"]
  end
  subgraph Engine["engine/ (vendored, unmodified)"]
    E1["assessment_component: GeminiAssessmentService"]
    E2["integration.treatment_runner + NICE_Guidelines.pdf (Chroma + MiniLM)"]
    E3["integration.therapy_runner: TherapySession + Therapy/*.json libraries"]
  end
  P1[("Google: Gemini / Gemma")]
  P2[("NVIDIA: Nemotron")]
  UI -- "JSON, cookie, X-Requested-With" --> API --> SVC --> DB
  SVC --> JOBS --> PORTS
  PORTS --> A1 --> E1 --> P1
  PORTS --> A2 --> E2 --> P1
  PORTS --> A3 --> E3
  E3 --> P1
  E3 --> P2
```

Rules the code follows: browsers never see engine IDs, models, providers or file paths; replies are written to the database **before** the engine is called; every engine call runs in a background job so a slow provider never blocks a request; sessions are pinned to the engine mode they started with (`assessments.engine_mode`).

## 2. Class diagram (UML)

```mermaid
classDiagram
  class EngineError { +code: str +message: str +retryable: bool }
  class TurnResult { +state +text +engine_question_ref +accepted_replies +end_reason +handoff }
  class AssessmentPort { <<interface>> +start(name, age) +reply(ref, qref, text) +stop(ref, qref) +get(ref) }
  class TreatmentPort { <<interface>> +generate(record) PlanResult }
  class TherapyPort { <<interface>> +start(record, previous, number, week) +reply(ref, text, history) +finish(ref, record, history, number) +alive(ref) }
  class EngineAssessment { mode: live|mock }
  class FixtureAssessment { mode: fixture }
  class EngineTreatment
  class FixtureTreatment
  class EngineTherapy { sessions: dict }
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
  class assessment_service { start() submit() end() view() after_complete() }
  class plan_service { create() patient_view() clinician_view() decide() }
  class therapy_service { start() reply() end() finish() interrupt() overview() }
  class review_service { queue() patients() case() assessment() plan_decision() session() }
  class core { adapter() patient_record() clinical_gate() enqueue() recover_jobs() with_reconnect() }
  assessment_service ..> AssessmentPort
  plan_service ..> TreatmentPort
  therapy_service ..> TherapyPort
  assessment_service ..> core
  plan_service ..> core
  therapy_service ..> core
  core ..> EngineError
  AssessmentPort ..> TurnResult
```

## 3. ERD

```mermaid
erDiagram
  users ||--o{ auth_sessions : has
  users ||--o| assignments : "patient assigned to"
  users ||--o{ assessments : takes
  assessments ||--|{ assessment_messages : contains
  assessments ||--o{ assessment_replies : "idempotent replies"
  assessments ||--o| plans : "hands off to"
  users ||--o{ plans : owns
  plans ||--o{ therapy_sessions : "drives"
  therapy_sessions ||--|{ therapy_messages : contains
  users ||--|| therapy_state : "keeps between sessions"
  users ||--o{ practices : "homework"
  therapy_sessions ||--o{ practices : assigns
  users { text id PK text role "patient|clinician" text email text password_hash int age }
  assessments { text id PK text engine_mode "pinned" text engine_ref "internal" text state text end_reason text handoff_json "schema 0.3.0, immutable" text outcome "clinician" }
  plans { text id PK text status "generating|ready|failed" text raw_text text decision "pending|approved|returned" text rationale }
  therapy_sessions { text id PK int number text state text agenda_json text summary_json text archive_json }
  therapy_state { text patient_id PK text state_json "goals, symptoms, homework, CBT/BA/IPT" text sessions_json }
  jobs { text id PK text kind text ref text status int attempts }
  audit { int id PK text actor_id text action text target }
```

The assessment handoff (`assessments.handoff_json`) is written once and never edited. Clinician decisions live in separate columns and tables, so a review never changes what the AI produced.

## 4. Sequence: one assessment reply

```mermaid
sequenceDiagram
  participant B as Browser
  participant A as API
  participant D as SQLite
  participant J as Job runner
  participant X as Adapter -> engine
  B->>A: POST /assessments/{id}/replies {question_id, text, key}
  A->>A: auth, ownership, safety pre-screen
  A->>D: save reply (queued), state = processing
  A-->>B: 202 view (processing)
  A->>J: enqueue assessment_turn
  J->>X: reply(ref, qref, text)
  alt provider slow or unavailable
    X-->>J: EngineError(retryable)
    J->>D: reconnecting = 1, backoff 2s, 5s, 10s, 20s, 30s...
    J->>X: same call again (idempotent)
  end
  X-->>J: TurnResult
  J->>D: save next question, state = awaiting_reply (or complete + handoff)
  B->>A: GET /assessments/{id} (poll)
  A-->>B: view
```

On completion the job calls `after_complete`: it checks the clinical gate and, if allowed, creates the plan row and enqueues `plan_generate`. On a restart, `core.recover_jobs()` re-runs every job that was queued or running; all handlers are idempotent.

## 5. Roles and permissions (RBAC)

Two roles. A patient only ever sees their own rows; a clinician only sees patients assigned to them (new patients are assigned to the first clinician in this demo). Admin functions (user and engine management) are not part of this build.

| Area | Patient | Clinician | Public |
|---|:-:|:-:|:-:|
| Sign up, sign in, sign out, `/me` | ✅ | ✅ | signup, login |
| Crisis resources, health | ✅ | ✅ | ✅ |
| Home, assessment, plan (patient view), therapy, practices | ✅ own | ❌ 403 | ❌ |
| Review queue, patients, case overview | ❌ 403 | ✅ assigned | ❌ |
| Assessment review: label, alternatives, evidence, transcript; record outcome | ❌ | ✅ assigned | ❌ |
| Full plan (with diagnosis and citations); approve or return with rationale | ❌ (sanitised plan only) | ✅ assigned | ❌ |
| Therapy session detail and transcript | ❌ | ✅ assigned | ❌ |
| Edit the AI handoff, transcript or generated plan | ❌ | ❌ | ❌ |

Enforcement: `current_user` (cookie → `auth_sessions`), `patient_only` / `clinician_only` dependencies, and per-row ownership or assignment checks in the services. Another user's id returns 404 so it is indistinguishable from a missing one. All non-GET calls need `X-Requested-With: hawen` (CSRF guard); cookies are HttpOnly, SameSite=Lax (Secure when `HAWEN_SECURE_COOKIES=1`); passwords use scrypt.

## 6. Storage

| What | Where | Notes |
|---|---|---|
| App data | `data/hawen.sqlite3` (WAL) | users, sessions, assessments and messages, plans, therapy sessions and messages, therapy state, practices, jobs, audit |
| Engine session files | `data/engine_sessions/assessment-<mode>/` | the assessment engine's own folder per session (prompts, logs): backend only, never served |
| Guideline index | `engine/integration/.chroma_nice/` | built from `Treatment Planning/NICE_Guidelines.pdf` on first plan, cached |
| Secrets | `.env` (not committed) | `GOOGLE_API_KEY`, `NVIDIA_API_KEY` |

Therapy sessions in live mode live in process memory while running; if the app restarts mid-session the session is closed with the turns already saved (`therapy_state` is not changed in that case).

## 7. Differences from the Phase 1 diagrams

| Phase 1 | As built |
|---|---|
| Engine adapter for assessment wraps the NVIDIA service | wraps `GeminiAssessmentService` (the new package's assessment) |
| Plan audit scores and a safety hold on therapy | removed: the judge is not part of the system |
| Objective-by-objective therapy stepper | therapy is non-sequential; step labels follow `CONTINUE` / `WRAP_UP` / `END_SESSION` and the active intervention |
| Postgres, SSE, separate worker | SQLite, polling every 1.5 s, in-process thread pool (the job table makes it restart-safe) |
| Researcher and admin roles, audit screens | not built; `audit` rows are written for key actions |
| Safety pre-screen (crisis wording) with clinician flags | assessment pre-screen and the engine's own filter are built; clinician safety flags, the CORE-10 rule and therapy-time handling (decision D11) are deferred |

## 8. Update after the P1 build and live testing

The engineering dossier `SOFTWARE_DESIGN_DOCUMENT.pdf` (also `.md` and `.html`) supersedes the sections above where they differ. Changes since this file was first written: the P1 features (check-ins, feedback, progress roadmap, activities, journal, profile, clinician progress, safety layers, talk) are built and listed in `IMPLEMENTATION_STATUS.md`; the crisis gate is a shared bilingual module (`backend/app/safety.py`); per-patient locks, partial unique indexes and atomic check-and-insert remove duplicate-start and duplicate-reply races; the assessment adapter switches a session to the engine's stronger fallback model after one failed turn and reads the real cause of an engine "failed" state from its status file (ADR-011); safety flags are raised for assessment, therapy, check-in item 6, journal, feedback and talk.
