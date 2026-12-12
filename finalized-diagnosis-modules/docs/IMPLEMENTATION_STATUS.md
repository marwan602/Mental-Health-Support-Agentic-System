# hawen: implementation status

Updated 2026-12-09. Scope: exactly the three modules in `Mental-Health-Support-Agentic-System-main (4).zip` (assessment, treatment planning, therapy), with the reviewed Figma design and the Phase 1 spec. Design of record: `docs/visuals/figma/` (25 frames) and `docs/visuals/added/` (added states). Verified by `backend/tests/e2e_ui.py` (real Chrome, 28 checks) unless noted.

## P0: must-ship pages (all built and passing)

| # | Page | Figma | Route | Role | Backend | Visible result that proves it works |
|---|---|---|---|---|---|---|
| 1 | Welcome | 01 | `/welcome` | public | none | "A little space for you." with email sign-in; Google and Apple shown as Coming soon |
| 2 | Sign in | 02 | `/signin` | all | `POST /api/auth/login` | lands on Home (patient) or Review queue (clinician) |
| 3 | Create account | 03 | `/signup` | public | `POST /api/auth/signup` | account created, age 18+ and password rules enforced, lands on Home |
| 4 | Home (first visit, in progress, plan states, practice) | 08, 09, m01, m02, m15 | `/home` | patient | `GET /api/home`, `POST /api/practices/{id}/toggle` | "Start Mental Health Assessment" on first visit; later this week's practice from therapy, tickable |
| 5 | Assessment intro | 04 | `/assessment/intro` | patient | `POST /api/assessments` | opens the interviewer's first question |
| 6 | Assessment chat (thinking, reconnecting, End early, safety) | 05, m03–m06 | `/assessment` | patient | `GET /api/assessments/{id}`, `POST …/replies`, `POST …/end` | each answer shows Saved ✓ then the next question; crisis wording opens the safety screen with 123 and 16328, not saved |
| 7 | Assessment results | 06, m07 | `/assessment/results` | patient | `GET /api/assessments/{id}` | gentle category, closing text, "not a confirmed clinical diagnosis"; no plan offered after ending early |
| 8 | Shaping your plan | m09 | `/plan/preparing` | patient | `GET /api/plan` | calm wait screen that opens the plan when it is ready |
| 9 | Treatment plan (goal and objectives, session by session) | 07, m10 | `/plan` | patient | `GET /api/plan` | 12 sessions with homework; no diagnosis codes, questionnaire names or citations; "Reviewed plan" after approval |
| 10 | Therapy hub | 10 | `/therapy` | patient | `GET /api/therapy`, `POST /api/therapy/sessions` | next session and focus; Start session |
| 11 | Therapy session (settling in, chat with step labels) | 11, m11, m12 | `/therapy/session/:id` | patient | `GET/POST /api/therapy/sessions/{id}…` | the guide's greeting from the plan, replies each turn, steps move Check-in → Agenda → Practice → Wrap-up |
| 12 | Session summary | m13 | `/therapy/session/:id/summary` | patient | `GET /api/therapy/sessions/{id}`, `POST /api/practices/{id}/toggle` | focus, this week's practice, next time |
| 13 | Crisis support | 18 | `/crisis` and the Crisis Help sheet on every patient page | patient/public | `GET /api/crisis` | Egypt numbers 123 and 16328 |
| 14 | Profile (name, email, sign out) | 17 (minimal) | `/profile` | all | `POST /api/auth/logout` | signs out |
| 15 | Review queue | 19, d03 | `/review` | clinician | `GET /api/review/queue` | due and done counts, the patient's assessment findings and plan |
| 16 | Assigned patients | 20 | `/review/patients` | clinician | `GET /api/review/patients` | list with search and filters |
| 17 | Case overview | 21 | `/review/patients/:pid` | clinician | `GET /api/review/patients/{pid}` | assessment, plan and sessions sections with Open |
| 18 | Assessment review (with evidence) | 22, m08, d04 | `/review/assessments/:id` | clinician | `GET /api/review/assessments/{id}`, `POST …/outcome`, `POST …/request-info` | provisional result, evidence quotes tied to transcript messages, Agree / Amend / Insufficient evidence saved separately |
| 19 | Plan review (with full plan) | 23, m18 | `/review/patients/:pid/plan` | clinician | `GET …/plan`, `POST …/plan/decision` | approval refused without a rationale, then approved; the patient's plan updates |
| 20 | Therapy session detail | m19 | `/review/sessions/:id` | clinician | `GET /api/review/sessions/{id}` | goal, agenda, recorded updates, transcript |
| 21 | Clinician profile (minimal) | 25 | `/profile` | clinician | `POST /api/auth/logout` | signs out |

## P1: all built (2026-12-09)

| Page | Figma | Route | Backend | Verified by |
|---|---|---|---|---|
| Session feedback | 12 | `/therapy/session/:id/feedback` | `POST /api/therapy/sessions/{id}/feedback` | `test_p1`, browser |
| Weekly CORE-10 check-in (item 6 opens crisis support and flags the clinician; no score shown) | 13 | `/checkin` | `GET /api/checkins/core10`, `POST /api/checkins` | `test_p1`, browser |
| Progress: growth roadmap drawn as a line graph with milestone pins | 14, m16, d05 | `/progress` | `GET /api/progress` | `test_p1`, browser |
| Activities (6 categories, 52 explainer cards from the therapy library, guided practices) | 15, m14 | `/activities`, `/activities/:key` | `GET /api/activities…`, `POST /api/activities/{id}/complete` | `test_p1`, browser |
| Journal | 16 | `/journal` | `GET/POST/DELETE /api/journal` | `test_p1`, browser |
| Profile: preferences, dark theme, notifications, quiet hours, trusted person, export, delete | 17 | `/profile` | `GET/PATCH /api/profile`, trusted-contact, `POST /api/me/export`, `POST /api/me/delete` | `test_p1`, browser |
| Crisis page with the trusted person | 18 | `/crisis` | `GET /api/crisis` | browser |
| Talk it through (scripted, between sessions) | m17 | `/talk` | `GET/POST /api/talk` | `test_p1` |
| Clinician progress and feedback; Approve or Escalate; safety flags with Mark handled | 24, 19 | `/review/patients/:pid/progress`, queue card | `GET …/progress`, `POST …/progress/decision`, `POST /api/review/safety/{id}/handled` | `test_p1` |
| Safety layers: assessment gate, therapy-time handling (decision D11), CORE-10 rule, journal, feedback, talk flags; Arabic wording covered | m06 | all chat pages | `safety.py`, `care_service.flag` | `test_edge_flows`, `test_p1` |

## Still deferred

| Item | Why |
|---|---|
| Google and Apple sign-in | needs client IDs from the team; shown as Coming soon |
| Notification delivery | preferences are stored; nothing is sent |
| Admin and researcher screens | not in the Figma; admin tasks use the seed account and the CLI |
| Automated accessibility audit and screen-reader testing | not run |
| Replacing the scripted "Talk it through" with a reviewed module | the therapy module has no between-session mode |

## Known gaps and small polish items

- Live provider results: see `SOFTWARE_DESIGN_DOCUMENT.md` §11.4 and `INTEGRATION_PREFLIGHT.md` §5.
- Review queue status words ("pending") are lowercase.
- The clinician transcript panel clips long text at its bottom edge on the assessment review page.
- Welcome background is a gradient plus the leaf line art, not the Figma watercolour image.
- Recent activity on the clinician queue is empty (no events are recorded for it yet).
