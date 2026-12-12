---
title: "hawen: how the app is built"
subtitle: "A plain-language engineering guide: stack, linkage, database, saving, tests and files"
author: "Prepared for Yasmin, 9 December 2026"
---

# Quick start: launching hawen on another computer

**What the other person needs.** The zip contains the app and the three AI modules, but not the libraries they run on, and not any keys. So they need more than keys:

| Need | Details |
|---|---|
| A Mac or Linux computer | Windows works only through WSL or Git Bash, because the start scripts are bash. |
| Python 3 | Built and tested on Python 3.14. Download from python.org. |
| Node.js with npm | Tested on Node 25. Download from nodejs.org. It builds the screens once. |
| Internet and about 5 GB free disk | Setup downloads the AI libraries (PyTorch and others). The first live treatment plan also downloads a small search model from Hugging Face (no key needed). |
| Two API keys (only for the real AI) | `GOOGLE_API_KEY` from Google AI Studio (used by the assessment, the plan writer and the therapist). `NVIDIA_API_KEY` from build.nvidia.com (used by the therapy reasoning agents). A free Google key works but waits because of per-minute and daily limits; a paid key removes the waiting. |

**Steps**

1. Unzip, open a terminal, and go into the folder: `cd assessment_app`
2. One-time setup (several minutes): `./setup.sh`. It creates the Python environment, installs everything, builds the screens and creates the settings file `.env`.
3. **Without keys** you can already run `./run.sh` and open `http://127.0.0.1:8000`. Every page works, using scripted stand-ins for the three modules (a demo of the screens, not real AI).
4. **For the real AI:** open `.env` in a text editor. Paste the Google key right after `GOOGLE_API_KEY=` and the NVIDIA key after `NVIDIA_API_KEY=` (no spaces, no quotes). Change the line to `HAWEN_MODE=live`. Save.
5. Start it: `./run.sh`, then open `http://127.0.0.1:8000`. Check `http://127.0.0.1:8000/api/health`: all three `missing_keys` lists should be empty.
6. Try it: sign up as a patient (age 18 or over) and follow `docs/DEMO_SCRIPT.md`. The clinician login is `clinician@hawen.demo` / `Clinician-demo-1`.

**Optional checks:** `cd backend && ../.venv/bin/python -m pytest tests -q` runs all server tests (no keys needed). `../.venv/bin/python tests/inspect_db.py --check` checks the database.

**Everyone gets their own data.** The database is created on the first start, so a teammate does not see your Yasmin account or conversations. Keys are personal; never send `.env` to anyone.

# 1. What hawen is, in one page

hawen is a web app for fictional adult patients. A person signs up, talks to an AI interviewer (Module 1, Assessment), receives a 12-week treatment plan written from that conversation (Module 2, Treatment planning), and then has therapy sessions with an AI therapist that follows the plan (Module 3, Therapy). A clinician account can read everything, review the assessment, approve the plan and see progress.

You open it in a browser at `http://127.0.0.1:8000`. Everything runs on your own Mac. Nothing is stored in the cloud except the text that is sent to the AI providers (Google and NVIDIA) while a module is thinking.

**The three AI modules are not rewritten by the app.** They live unchanged in the folder `engine/` (taken from your integrated zip, except for the one change described in section 11). The app talks to them through three small "adapter" files, so the AI can be swapped without touching the screens or the database.

# 2. The technology stack

| Layer | What it is | Version here | Why this choice |
|---|---|---|---|
| Screens (front end) | **React** with **TypeScript**, built by **Vite**, pages joined by **react-router** | React 18.3, Vite 5.4, TypeScript 5.5, react-router 6.26 | React turns your Figma screens into reusable pieces. TypeScript catches wrong data shapes before the browser runs them. Vite builds it into plain files. |
| Styling | One hand-written stylesheet, `frontend/src/styles.css` | n/a | Matches the reviewed Figma look (calm greens, soft cards) with no extra libraries. |
| Server (back end) | **Python** with **FastAPI**, run by **uvicorn** | Python 3.14, FastAPI 0.165, uvicorn 0.56 | The three AI modules are Python, so the server is Python too. FastAPI gives automatic request checking. |
| Data checking | **pydantic** | 2.14 | Every request is checked (types, lengths) before the code uses it. |
| Database | **SQLite**, an **SQL** database kept in one file | built into Python | See section 4. Not MongoDB. |
| Passwords | **scrypt** hashing | built into Python | Passwords are never stored; only a one-way hash. |
| Tests | **pytest** (server), **Playwright with Chrome** (browser) | n/a | Section 8. |

**Languages used:** TypeScript/TSX for the screens (about 2,900 lines in `frontend/src`), Python for the server (about 3,100 lines in `backend/app`), SQL for the database (inside `db.py`), and plain-text prompts inside the AI engine.

# 3. How the pieces are linked

```
 Your browser                                   Your Mac (one process: ./run.sh)
+----------------+   HTTP + cookie   +-----------------------------------------------+
| React screens  | ----------------> | FastAPI server (backend/app/main.py)          |
| (frontend/dist)| <---------------- |   checks the login cookie, validates input     |
+----------------+    JSON answers   |        |                                       |
                                     |        v                                       |
                                     |  Services: assessment, plan, therapy, care,    |
                                     |            review   (the app's own rules)      |
                                     |        |                    |                  |
                                     |        v                    v                  |
                                     |  SQLite file          Job runner (background)  |
                                     |  data/hawen.sqlite3        |                   |
                                     |                            v                   |
                                     |            Adapters  (the ONLY code that       |
                                     |            touches the AI engine)              |
                                     +-----------------------|-----------------------+
                                                             v
                                       engine/  Module 1, 2, 3  -->  Google Gemini / Gemma, NVIDIA
```

**Following one patient answer through the system**

1. You type an answer and press send. The screen sends `POST /api/assessments/{id}/replies` with your text and a random "idempotency key" (so a double click is not counted twice).
2. The server checks your login cookie, checks the request shape, and runs the safety screen on your words (English and Arabic).
3. In one database transaction it saves your answer as a row in `assessment_replies` and `assessment_messages`, and creates a row in `jobs`. Your answer is now saved, whatever happens next.
4. The screen gets "accepted" immediately. It then asks `GET /api/assessments/{id}` every 1.5 seconds.
5. The job runner picks up the job and calls the assessment adapter, which calls the real engine. The engine calls Gemini and writes the next question.
6. The adapter returns the question. The server saves it as an `assessment_messages` row and marks the job `done`.
7. The next poll returns the new question and the screen shows it.

If the provider is slow or the internet drops at step 5, the job waits and retries (2, 5, 10, 20, then 30 seconds, for up to ten minutes). If the provider's daily limit is reached, the assessment is paused with your answer kept, and it resumes after about five minutes when you return.

**How the three modules hand over to each other**

| Hand-over | What is passed | Where it is stored |
|---|---|---|
| Module 1 to Module 2 | The assessment hand-off (evidence quotes, provisional label, open questions, schema 0.3.0). A clinical gate decides first whether a plan is allowed (it is blocked if the patient stopped, nothing was found, or information is insufficient). | `assessments.handoff_json`, then a row in `plans` pointing at the assessment |
| Module 2 to Module 3 | The plan text with its weekly timeline. | `plans.raw_text`; each `therapy_sessions` row has a `plan_id` |
| Module 3 to the next session | A summary: homework, goals, coping skills, next topics. | `therapy_sessions.summary_json`, `therapy_state`, and homework rows in `practices` |

# 4. The database

## 4.1 SQL, not MongoDB

hawen uses **SQLite**, which is an SQL (relational) database. MongoDB was not used. Reasons:

* The data is strongly related: a plan belongs to an assessment, a session belongs to a plan, a message belongs to a session. SQL enforces those links with foreign keys; MongoDB would leave that to the code.
* Safety-relevant rules ("only one open assessment per patient", "a reply counts once") are enforced by the database itself with unique indexes and transactions.
* SQLite needs no installation, no server and no password. The whole database is one file you can copy.

For a real deployment you would move to **PostgreSQL** (same SQL, same table design). Only `backend/app/db.py` would change.

## 4.2 Where it lives

| What | Where | Notes |
|---|---|---|
| The database | `~/assessment_app/data/hawen.sqlite3` | Also `hawen.sqlite3-wal` and `-shm`: SQLite's working files. Keep the three together. |
| The AI engine's own session files | `~/assessment_app/data/engine_sessions/` | One folder per assessment with the engine's saved dialogue and `status.json`. |
| Your API keys | `~/assessment_app/.env` | Never inside the database or the zips. |

The database runs in "WAL" mode with foreign keys switched on, so a sudden stop (power cut, closed laptop) does not corrupt it.

## 4.3 The tables (22) and what each holds

| Table | Holds | Linked to |
|---|---|---|
| `users` | Patients and clinicians: name, email, age, role, password hash | parent of almost everything |
| `auth_sessions` | Who is signed in: a hash of the login token and its expiry | `users` |
| `assignments` | Which clinician looks after which patient | `users` (twice) |
| `assessments` | One assessment: state, closing text, the hand-off (JSON), reviewer outcome | `users` |
| `assessment_messages` | Every interviewer question and patient answer, numbered 1, 2, 3... | `assessments` |
| `assessment_replies` | The accepted answers with their idempotency key (stops double counting) | `assessments` |
| `plans` | The treatment plan text, its status, the clinician's decision and rationale | `users`, `assessments` |
| `therapy_sessions` | One therapy session: number, state, agenda, phase, summary | `users`, `plans` |
| `therapy_messages` | Every therapist and patient message in a session | `therapy_sessions` |
| `therapy_state` | The running memory carried from session to session | `users` |
| `practices` | Homework items, ticked or not | `users` |
| `session_feedback` | The 1 to 5 rating after a session | `therapy_sessions` |
| `checkins` | Weekly CORE-10 check-ins (score and the 0 to 100 "lightness" level used for the progress road) | `users` |
| `safety_flags` | Moments the safety screen flagged for the clinician | `users` |
| `journal_entries` | The patient's journal | `users` |
| `user_prefs` | Settings such as notifications | `users` |
| `trusted_contacts` | A person to contact in a crisis | `users` |
| `progress_reviews` | The clinician's reviews of progress | `users` (patient and clinician) |
| `activity_logs` | Which wellbeing activities were done | `users` |
| `talk_messages` | The "Talk it through" chat between sessions | `users` |
| `jobs` | Background work (generate a plan, send an answer to the AI) so it survives a restart | by reference |
| `audit` | A log of important actions (sign-in, plan decision, deletion) | `users` |

## 4.4 How the tables connect

```
users --< assessments --< assessment_messages
  |            |    \--< assessment_replies
  |            \--< plans --< therapy_sessions --< therapy_messages
  |                                  \--- session_feedback
  |--< practices   |--< checkins   |--< journal_entries   |--< safety_flags
  |--< talk_messages  |--< user_prefs  |--< trusted_contacts  |--< activity_logs
  |--< therapy_state  |--< auth_sessions  |--< progress_reviews
  \--< assignments >-- (clinician user)
( A --< B  means: one A has many B )
```

## 4.5 Looking inside it yourself

Start the app once so the file exists, then, from `~/assessment_app/backend`:

| You want to | Run |
|---|---|
| See every table, row count and columns | `../.venv/bin/python tests/inspect_db.py` |
| Check the database is healthy (21 rules) | `../.venv/bin/python tests/inspect_db.py --check` |
| Read one person's whole journey in order | `../.venv/bin/python tests/inspect_db.py --patient their@email.com` |
| Look at the newest rows of a table | `../.venv/bin/python tests/inspect_db.py --table assessment_messages --limit 20` |

`inspect_db.py` is read-only. It cannot change or break anything, and it never prints password hashes or login tokens. If you prefer a window, the free app **DB Browser for SQLite** opens `data/hawen.sqlite3` directly (close it before starting the app, or open it read-only).

Handy questions in plain SQL (run with `sqlite3 data/hawen.sqlite3 "..."`):

```sql
-- Every patient and how far they got
SELECT u.name, a.state AS assessment, p.status AS plan, count(t.id) AS sessions
FROM users u LEFT JOIN assessments a ON a.patient_id=u.id
LEFT JOIN plans p ON p.patient_id=u.id LEFT JOIN therapy_sessions t ON t.patient_id=u.id
WHERE u.role='patient' GROUP BY u.id;

-- The words of the latest assessment, in order
SELECT seq, speaker, text FROM assessment_messages
WHERE assessment_id=(SELECT id FROM assessments ORDER BY created_at DESC LIMIT 1) ORDER BY seq;

-- Anything flagged for the clinician and not yet handled
SELECT created_at, source, detail FROM safety_flags WHERE handled_at IS NULL;
```

# 5. Where the AI plugs in (and how to swap it)

| Piece | File | What it does |
|---|---|---|
| The contract | `backend/app/ports.py` | Three interfaces: assessment, treatment, therapy. The rest of the app only knows these. |
| Real engines | `backend/app/adapters/assessment.py`, `treatment.py`, `therapy.py` | The only files that import `engine/`. They also translate provider errors into plain app errors (retry, daily limit, and so on). |
| Stand-ins | the `Fixture...` classes in the same files | Scripted versions that need no keys. They make the app testable without spending API calls. |
| Switches | `.env` (`HAWEN_MODE`, `HAWEN_<MODULE>_MODE`, model names, `HAWEN_TREATMENT_BACKEND`) | `fixture` is scripted, `mock` is the engine's offline mode (assessment only), `live` is real. Details in `docs/SWITCHING_PROVIDERS.md`. |

# 6. Saving, closing, and coming back (your questions)

**"I tried this as Yasmin. Is it saved? Where? How?"**
Yes. Every answer is saved in the database file `~/assessment_app/data/hawen.sqlite3` the moment the server accepts it, before the AI replies. Your conversation, the plan, the therapy session and its summary are all rows in that file. Right now the file holds your Yasmin account (the email you signed up with), your 13-answer assessment, the plan and one completed therapy session.

**"If I close the runtime and open it later, can I enter as the same Yasmin?"**
Yes, in two ways:

1. **Same browser, within 14 days:** just open `http://127.0.0.1:8000`. The browser still holds a login cookie, and the matching record is in the database table `auth_sessions`, which survives a restart, so you land inside your account.
2. **Any time:** press Sign in and use your email and password. You get the same account and the same history. (The test `test_data_and_login_survive_closing_and_reopening_the_app` proves both paths.)

To start it again: `cd ~/assessment_app && ./run.sh`.

| Situation | What happens |
|---|---|
| You close the browser tab and return | You are still signed in. An assessment in progress shows on Home as "continue". |
| You stop the server (Ctrl+C) in the middle of an assessment | The answer is saved. After restart the unfinished background work is re-run automatically and the conversation continues. |
| You stop the server in the middle of a live therapy session | The AI therapist's live memory is lost (a limit of the therapy engine). The app closes that session using the turns already saved, and you start the next one. |
| You press Sign out | The login token is deleted from `auth_sessions`. Your data stays. |
| You clear browser cookies | You are signed out. Sign in again with email and password. |
| You open the app on another computer | It will not be there. The data lives on this Mac only. |
| You forget your password | There is **no password reset yet** (listed in section 10). The password is stored only as a hash, so it cannot be recovered. |
| You press "Delete my account" in Profile | Every row belonging to you is deleted (tested), and the login is removed. |
| You want a copy of your data | Profile > Export gives a file of your information (it contains no password). |

**Backing up the whole app's data:** stop the app, then copy the folder `~/assessment_app/data`. Or, while it runs, `sqlite3 data/hawen.sqlite3 ".backup /path/to/backup.sqlite3"`.

**Starting from an empty database:** stop the app, delete `data/hawen.sqlite3`, `data/hawen.sqlite3-wal` and `data/hawen.sqlite3-shm` (and `data/engine_sessions`), start again. The demo clinician account is recreated on start.

**Demo clinician login:** `clinician@hawen.demo` / `Clinician-demo-1`.

# 7. Security basics in place

| Protection | How |
|---|---|
| Passwords | scrypt hash with a random salt; minimum strength rules (letters of any language, digits) |
| Login | an HTTP-only cookie holding a random token; only its hash is in the database; valid for 14 days |
| Cross-site requests | every changing request must carry the header `X-Requested-With: hawen` |
| Brute force | 8 failed logins per 10 minutes per email, then a pause |
| Privacy between patients | a patient can read only rows with their own id (tested); a clinician sees only assigned patients |
| Crisis wording | English and Arabic phrases are stopped before reaching the AI, saved as a flag for the clinician, and the screen opens Crisis Help (Egypt: ambulance 123, hotline 16328) |
| Diagnosis wording | the patient never sees a disorder name or a score; clinicians do |

# 8. The tests, and what each one proves

Run all server tests (about 20 seconds, no internet, no keys needed):

```
cd ~/assessment_app/backend && ../.venv/bin/python -m pytest tests -q
```

| File | Tests | What it proves |
|---|---|---|
| `test_contract_assessment.py` | 32 | The assessment adapter obeys its contract, on both the stand-in and the engine's offline mode: start, resume, duplicates, wrong question, stop early, errors, switching models. |
| `test_edge_auth.py` | 59 | Sign-up and sign-in rules, weak passwords, Arabic passwords, rate limit, cookies, cross-site header, ownership between patients. |
| `test_edge_flows.py` | 40 | Awkward real-life cases: double clicks, two tabs, stale pages, provider daily limit, empty sessions, gate branches. |
| `test_p1.py` | 44 | The secondary pages: check-ins, journal, activities, progress, safety flags, export, account deletion, "Talk it through", clinician reviews. |
| `test_real_modules.py` | 10 | The real treatment and therapy engine code runs (with the provider faked): plan parsing, NICE retrieval, therapy orchestration, provider switching. |
| `test_pipeline_orchestration.py` | 2 | The package's own end-to-end orchestrator runs all three modules in order and resumes. |
| `test_journey.py` | 4 | A complete patient journey through the real API, and a clinician review. |
| `test_recovery.py` | 3 | Unfinished background work is re-run after a restart. |
| `test_wording.py` | 8 | The interviewer wording safeguards (section 11) and that a patient's closing text never names a disorder. |
| `test_database_integrity.py` | 10 | **Database meaning, see below.** |
| **Total** | **212** (203 in the Nancy version, which lacks the wording tests) | |

Other checks (run separately): `e2e_ui.py` (30 steps) and `e2e_edge_ui.py` (21 steps) drive real Chrome through the screens; `smoke_restart.py` (9 steps) kills a real server mid-conversation and restarts it; `live_journey.py`, `live_treatment.py`, `live_therapy.py`, `e2e_live_ui.py` use your real API keys; `live_interview_probe.py` replays a saved conversation through the live interviewer.

## 8.1 The database tests

These answer "is the data meaningful, and do I know where everything is?". They run a full journey (sign up, assessment, plan, therapy session, check-in, journal) and then inspect the database itself.

| Test | What it proves |
|---|---|
| a full journey leaves a consistent database | All 21 health rules pass (no broken links, no gaps in message numbers, no impossible states) |
| rows for each module are linked to the same patient | assessment, plan and therapy session point at each other in the right order; a clinician is assigned; homework, check-in, journal and audit rows exist |
| passwords and login tokens are never stored in the clear | the password text is nowhere in the database; the cookie token is stored only as a hash; the export contains no password |
| login sessions last two weeks | the stored expiry is 14 days ahead |
| data and login survive closing and reopening | a brand-new app start reads the same file; the saved cookie still works; email and password reaches the same account |
| wrong password and logout do not expose or delete data | a bad login is refused; after logout the old session is dead; the data is untouched |
| patients cannot see each other's rows | a second patient cannot open the first one's assessment |
| the clinician sees the patient | the assignment row makes the patient appear in the clinician's list |
| deleting an account removes every row | wrong password refuses; correct password removes the person from 12 tables, their messages too, and leaves no orphans |
| the checker really detects damage | a deliberately broken copy (a plan with no assessment, a plain-text password) is reported, so a clean result means something |

# 9. What is in each folder and file

Top level of the zip, `assessment_app/`:

| Path | Contains |
|---|---|
| `setup.sh` | One-time setup on a new computer: environment, libraries, screens, `.env` |
| `run.sh` | Starts the app |
| `.env.example` | Template of settings and keys. Copy it to `.env` and fill it in. |
| `README.md` | Short start-up notes |
| `engine/` | The three AI modules, from your integrated zip: `Assessment_Diagnosis_Integration/` (Module 1), `Treatment Planning/` (NICE guideline PDF used for retrieval), `Therapy/` (45 intervention cards plus 52 psychoeducation cards), `integration/` (the package's own plan and therapy runners, orchestrator and seam tests) |
| `backend/` | The server, described next |
| `frontend/` | The screens, described below |
| `docs/` | Documents, listed last |

**`backend/app/` (the server, about 3,100 lines)**

| File | Job |
|---|---|
| `main.py` | All 53 web routes, login handling, start-up (creates the database and the demo clinician) |
| `config.py` | Reads `.env`; modes, model names, crisis numbers, session length |
| `db.py` | The table definitions, transactions, locks, ids and timestamps |
| `core.py` | The background job runner, retry with waiting, restart recovery |
| `ports.py` | The three interfaces and the error type |
| `adapters/assessment.py`, `treatment.py`, `therapy.py` | Real engine plus scripted stand-in for each module; error translation; fallback model for the assessment |
| `assessment_service.py` | Assessment rules: start, answer, finish, pause on daily limit, results, patient-safe closing text |
| `plan_service.py`, `plan_text.py` | Create the plan after the clinical gate; turn plan text into goal, objectives and weeks; strip clinician-only text for the patient |
| `therapy_service.py` | Therapy rules: sessions, phases, ending, summaries, homework |
| `care_service.py` | Everything else for the patient: check-ins, progress road, activities, journal, profile, export, delete, "Talk it through", clinician progress |
| `review_service.py` | The clinician side: queue, case view, assessment outcome, plan decision |
| `safety.py` | The English and Arabic crisis-wording screen |
| `security.py` | Password hashing and verification |
| `faults.py` | Controlled failures used by tests to simulate a provider outage |

**`backend/tests/`**: the test files in section 8, plus `conftest.py` (shared helpers; every test starts the app on a fresh temporary database), `fixtures/real_plan.txt` (a real generated plan), `inspect_db.py` (the read-only database tool) and the live scripts.

**`frontend/src/` (the screens, about 2,900 lines)**

| File | Job |
|---|---|
| `App.tsx` | The list of pages and which need a login (patient pages, clinician pages) |
| `api.ts`, `auth.tsx`, `hooks.ts` | Talking to the server, the signed-in user, automatic refresh (polling) |
| `theme.ts`, `styles.css`, `util.ts` | Colours and spacing, styles, small helpers (such as the daily-limit message) |
| `components/` | `Shell.tsx` (sidebar and layout), `Chat.tsx` (the conversation view), `CrisisSheet.tsx`, `ui.tsx` (buttons, cards) |
| `pages/` | One file per screen: `Welcome`, `Auth` (sign in, sign up), `Home`, `Assessment`, `Results`, `Plan`, `Therapy`, `TherapySession`, `Checkin`, `Progress`, `Activities`, `Journal`, `Talk`, `Profile`, `CrisisPage`, `Feedback`, and the clinician screens `ReviewLists`, `ReviewAssessment`, `ReviewPlan`, `ReviewProgress` |
| `dist/` (not in the zip) | The built website. It is created by `npm run build`, which `run.sh` does for you. |

**`docs/`**

| File | Contains |
|---|---|
| `HAWEN_BUILD_GUIDE.docx` | This guide |
| `SOFTWARE_DESIGN_DOCUMENT.pdf` / `.html` / `.md` | The engineering dossier: requirements, roles, class and sequence diagrams, test results, defect log |
| `APP_APPROVAL_SPEC.md` | The Phase 1 design specification |
| `BUILD_ARCHITECTURE.md`, `API_CONTRACT.md` | Architecture and every web route with its inputs and outputs |
| `INTEGRATION_PREFLIGHT.md` | What was checked in the three modules before building |
| `IMPLEMENTATION_STATUS.md`, `RESUME.md` | Page-by-page status and how to continue the work |
| `DEMO_SCRIPT.md` | A step-by-step flow for demonstrating the three modules |
| `SWITCHING_PROVIDERS.md` | How to change keys, vendors and models |
| `DEPLOYMENT.md` | Notes for putting it online later |
| `ENGINE_CHANGES.md` | The one change made inside the engine (section 11) |
| `screenshots/`, `visuals/`, `build_docs.py`, `_*.md` | Figures (`visuals/built/` holds the diagrams of the app as built) and the files the dossier is built from |

# 10. Known limits and what is still to add

* No password reset, no email verification, only one demo clinician (no clinician sign-up).
* No real Google or Apple sign-in; no real notifications; no Terms or Privacy pages.
* Runs on one computer over plain HTTP. A real deployment needs HTTPS, backups and PostgreSQL.
* The crisis screen is keyword-based; it is a demo safeguard, not a clinical tool.
* The AI interviewer is not clinically validated and its wording varies from run to run.
* A live therapy session is lost if the server stops (the app closes it from the saved turns).
* The interface is English only (no Arabic right-to-left layout yet); only Chrome was tested.
* The free Google key has per-minute and per-day limits; a paid key removes the waiting.

# 11. The two versions: "Nancy" and the improved interviewer

Both zips contain everything described above. They differ only in how the **assessment interviewer speaks**, plus the code that protects what the patient sees.

| | **Nancy version** | **Improved-wording version** |
|---|---|---|
| Interviewer prompts (`engine/.../assessment_component/run.py` and `prompts/conversation.txt`) | As delivered | Rewritten: short turns, no stock openers such as "It sounds like", no invented feelings, never re-ask what was said, admit "you did tell me", follow up on "sometimes in the past" |
| Safety net in code (`run.py`) | none | repeated or stock openings and invented intensifiers are removed before the question is spoken |
| Patient closing text (`assessment_service.py`) | shows the engine's wording, which can include a disorder name | sentences that name a disorder are removed for the patient; clinicians still see them |
| Model fallback (`adapters/assessment.py`) | switches to the stronger model after any timeout | switches only after a real validation dead-end (a plain timeout just retries) |
| Server tests | 203 | 212 (adds `test_wording.py` and one more fallback test) |

Reason for the change: in a real 13-answer conversation, 7 of 12 questions began "It sounds...", the interviewer added feelings the patient never said ("overwhelming", "heavy"), asked when the problem began after "yesterday" had been said twice, and ignored "i just told u". After the change, a replay of the same answers had no "It sounds" openers, no repeated "when did it start", and followed up on the past episode. The Nancy version keeps the earlier behaviour exactly as demonstrated.

# 12. Appendix: diagrams of the app as built

These come from the Software Design Document (`SOFTWARE_DESIGN_DOCUMENT.pdf`, section 5 to 7), which explains each one. Each image is a high-resolution PNG in `docs/visuals/built/`; zoom in if the text looks small.

![Use cases](visuals/built/diagram_01.png){width=6.5in}

![System context](visuals/built/diagram_02.png){width=6.5in}

![Containers and components](visuals/built/diagram_03.png){width=6.5in}

![Deployment view](visuals/built/diagram_04.png){width=6.5in}

![Class diagram: ports, adapters, services](visuals/built/diagram_05.png){width=6.5in}

![Class diagram: domain objects](visuals/built/diagram_06.png){width=6.5in}

![Class diagram: frontend](visuals/built/diagram_07.png){width=6.5in}

![Sequence: one assessment turn, with reconnect](visuals/built/diagram_08.png){width=6.5in}

![Sequence: assessment to plan to therapy](visuals/built/diagram_09.png){width=6.5in}

![State machine 1](visuals/built/diagram_10.png){width=6.5in}

![State machine 2](visuals/built/diagram_11.png){width=6.5in}

![State machine 3](visuals/built/diagram_12.png){width=6.5in}

![State machine 4](visuals/built/diagram_13.png){width=6.5in}

![Activity: the patient journey](visuals/built/diagram_14.png){width=6.5in}

*The Word version of this guide continues with Part B, the Phase 1 blueprint. Its source is `APP_APPROVAL_SPEC.md`.*
