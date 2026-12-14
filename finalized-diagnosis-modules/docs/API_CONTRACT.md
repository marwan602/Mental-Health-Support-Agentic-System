# hawen API contract (as built)

Base path `/api`. JSON in and out. Auth is an HttpOnly cookie `hawen_session`; every non-GET request must send the header `X-Requested-With: hawen` (CSRF guard). Errors are `{ "error": { "code": "...", "message": "..." } }` with the HTTP status noted below. Times are ISO-8601 UTC.

The browser never sees engine IDs, model names, provider names or file paths.

## Auth

| Method & path | Body | Result |
|---|---|---|
| `POST /auth/signup` | `{name, email, password, age}` (age ≥ 18, password ≥ 8 chars with a letter and a number) | 201 `{user}` + cookie. 422 `AGE_NOT_ELIGIBLE` / `WEAK_PASSWORD`, 409 `EMAIL_TAKEN` |
| `POST /auth/login` | `{email, password}` | 200 `{user}` + cookie. 401 `BAD_CREDENTIALS` |
| `POST /auth/logout` | – | 204 |
| `GET /me` | – | 200 `{user}`. 401 `UNAUTHENTICATED` |

`user` = `{id, name, email, role: "patient" | "clinician", age}`.

## Crisis (public)

`GET /crisis` → `{country: "EG", emergency: {label: "Ambulance", number: "123"}, hotline: {label: "Egypt mental-health hotline", number: "16328"}}`

## Patient: home

`GET /home` →
```json
{
  "stage": "assessment_not_started | assessment_in_progress | assessment_done_no_plan | plan_generating | plan_ready | plan_approved | plan_returned",
  "assessment": {"id": "...", "state": "awaiting_reply|processing|complete", "accepted_replies": 3} ,
  "plan": {"status": "none|generating|ready|approved|returned|failed"},
  "next_session": {"number": 1, "focus": "Assessment & Psychoeducation", "can_start": true, "reason_blocked": null},
  "active_session_id": null,
  "practices": [{"id": "...", "text": "Begin daily mood monitoring", "done": false, "from_session": 1}],
  "recent_activities": []
}
```
`assessment` and `plan` may be `null`. `POST /practices/{id}/toggle` → `{id, done}`.

## Assessment (module 1)

`AssessmentView`:
```json
{
  "assessment_id": "...",
  "state": "awaiting_reply | processing | complete | failed",
  "question": {"question_id": "q_...", "seq": 3, "text": "…"},
  "messages": [{"speaker": "interviewer|patient", "text": "…", "question_id": "q_..."}],
  "accepted_replies": 2,
  "end_reason": null,
  "reconnecting": false,
  "closing_text": null,
  "result": null
}
```
When `state = "complete"`: `question` is null, `closing_text` is the interviewer's closing text and `result` =
```json
{"title": "Depression-related symptoms", "summary": "…", "provisional": true,
 "not_diagnosis_notice": "This is not a confirmed clinical diagnosis.",
 "plan_available": true, "stopped_early": false}
```
`reconnecting = true` while the worker is retrying a slow or unavailable provider (UI shows "Still working on it", no button).

| Method & path | Body | Result |
|---|---|---|
| `POST /assessments` | – | 201 `AssessmentView` (creates, or returns the patient's in-progress one). 409 `ASSESSMENT_EXISTS` if one is already complete (use `GET /assessments/current`) |
| `GET /assessments/current` | – | 200 `AssessmentView` of the latest one, 404 `NONE` |
| `GET /assessments/{id}` | – | 200 `AssessmentView` (poll every 1.5 s while `processing`) |
| `POST /assessments/{id}/replies` | `{question_id, text, idempotency_key}` | 202 `AssessmentView` with `state: "processing"`. Same key and text returns the stored view. 409 `REPLY_CONFLICT`, 409 `QUESTION_MISMATCH`, 422 `OUT_OF_SCOPE_CONTENT` (crisis or questionnaire wording: UI opens the safety screen), 422 `INVALID_INPUT` |
| `POST /assessments/{id}/retry` | – | 202 `AssessmentView` (`processing`). Retries a failed or provider-paused saved reply without retyping (`can_retry: true`). 409 `ASSESSMENT_REPLAY_UNRECOVERABLE` if no recoverable reply exists |
| `POST /assessments/{id}/resume` | – | 200 `AssessmentView` (resumes a participant-paused assessment) |
| `POST /assessments/{id}/end` | – | 202 `AssessmentView` (processing, then complete with `stopped_early: true`) |

## Treatment plan (module 2)

`GET /plan` →
```json
{
  "status": "none | generating | ready | approved | returned | failed",
  "gate": {"allowed": true, "reasons": []},
  "plan": {
    "goal": "…",
    "problem": "…",
    "objectives": [{"n": 1, "title": "…", "interventions": ["…"]}],
    "weeks": [{"week": 1, "session": 1, "focus": "Assessment & Psychoeducation", "summary": "…", "homework": "…"}],
    "monitoring": "…", "safety": "…", "gaps": "…", "references": "…"
  },
  "decision": {"state": "pending|approved|returned", "rationale": null}
}
```
`plan` is null until `ready`. Diagnosis codes and questionnaire names in the generated text are kept out of this patient view; the clinician view has the raw text.

`POST /plan/generate` → 202 `{status: "generating"}` (403 `GATE_BLOCKED` with `reasons`, 409 `PLAN_EXISTS`). The app also starts this automatically when an assessment completes and the gate allows it. Poll `GET /plan` every 2 s.

## Therapy (module 3)

`TherapyView`:
```json
{
  "session_id": "...", "number": 2,
  "state": "preparing | awaiting_reply | processing | complete | failed",
  "reconnecting": false,
  "agenda": {"goal": "…", "objectives": [{"phase": "CHECK_IN|EXPLAIN_AGENDA|WORK|CLOSING", "title": "…"}]},
  "phase": "check_in | agenda | practice | wrap_up",
  "messages": [{"speaker": "therapist|patient", "text": "…"}],
  "practice_card": {"title": "Thought record"},
  "summary": null
}
```
`summary` (when complete) = `{"focus": "…", "homework": ["…"], "next_topics": ["…"], "delivered": ["…"]}`.

| Method & path | Body | Result |
|---|---|---|
| `GET /therapy` | – | 200 `{sessions: [{session_id, number, state, focus, completed_at}], next_session, active_session_id}` |
| `POST /therapy/sessions` | – | 201 `TherapyView` with `state: "preparing"` (a job plans the agenda, 30–60 s live). 403 `PLAN_NOT_READY`, 409 `SESSION_ACTIVE` |
| `GET /therapy/sessions/{id}` | – | 200 `TherapyView` (poll every 1.5 s while `preparing` or `processing`) |
| `POST /therapy/sessions/{id}/replies` | `{text, turn_id}` | 202 `TherapyView` (`processing`). Same `turn_id` is idempotent |
| `POST /therapy/sessions/{id}/retry` | – | 202 `TherapyView` (`preparing` or `processing`). Retries a `failed` session start, patient turn, or finish without losing saved messages (`can_retry: true`). 409 `SESSION_RETRY_UNAVAILABLE` if not failed |
| `POST /therapy/sessions/{id}/end` | – | 202 `TherapyView`; the session is finished and summarised |

## Health & preflight (public)

`GET /health` → `{ok: true, ready: bool, modes: {assessment, treatment, therapy}, missing_keys: {...}, nice_index: {ready, chroma_indexed, pdf_present}, engine_root: "..."}`

## Clinician

| Method & path | Result |
|---|---|
| `GET /review/queue` | `{due: 2, done: 1, items: [{patient_id, name, kind: "assessment|plan|session", label, due: "today|…", status}], recent: [{text, at}]}` |
| `GET /review/patients?filter=all\|assessment\|plan` | `{patients: [{patient_id, name, status_line, kind}]}` |
| `GET /review/patients/{pid}` | `{patient: {id, name, age}, case_status, sections: [{key: "assessment|plan|sessions", title, status, open: true}]}` |
| `GET /review/assessments/{assessment_id}` | `{patient, category, ended_because, provisional: true, label_display, alternatives: [{label, reason}], limits: [], evidence: [{finding_id, topic, status, quote, message_id}], planning_context: [{field, status, statements}], open_questions: [{question, why_it_matters}], next_step_preference, transcript: [{message_id, speaker, text}], outcome: {state, interpretation}}` |
| `POST /review/assessments/{id}/outcome` `{outcome: "agree\|amend\|insufficient_evidence", interpretation}` | 200 saved (separate from the AI handoff) |
| `POST /review/assessments/{id}/request-info` `{note}` | 200 |
| `GET /review/patients/{pid}/plan` | `{status, plan (as in patient view plus diagnosis), raw_text, decision}` |
| `POST /review/patients/{pid}/plan/decision` `{decision: "approve\|return", rationale}` (rationale required) | 200 |
| `GET /review/sessions/{id}` | `{number, goal, agenda, delivered, updates: {thoughts[], homework[], coping[], risk_note}, transcript[], feedback}` |

## Statuses used by the UI

Assessment end reasons shown as friendly text: `completed`, `participant_stop`, `question_limit`, `no_more_topics`, `no_direction`, `engine_limit`.

## As-built additions (backend)

These fields and endpoints exist in addition to the contract above; they are all optional for a client.

- `GET /api/health` (public) → `{ok, modes: {assessment, treatment, therapy}, missing_keys: {module: [KEY…]}}`. Used by the startup check and the demo script.
- `AssessmentView.error` and `TherapyView.error`: a short code and message when `state = "failed"` (for example `MISSING_KEYS: Missing API key(s): GOOGLE_API_KEY`). A missing key is also returned as HTTP 503 `MISSING_KEYS` by the calls that start a module.
- `AssessmentView.result.plan_status` (`none | generating | ready | failed`) alongside `plan_available`. `plan_available` is decided by the clinical gate (stopped early, `NO_DISORDER`, `INSUFFICIENT_INFORMATION` or a declined next step give `false`), so it never races with plan creation.
- `GET /home` also returns `user: {name}`. `stage = "assessment_done_no_plan"` is used both when the gate blocks the plan and when plan generation failed (`plan.status = "failed"`); in the failed case `POST /plan/generate` regenerates it.
- `GET /review/queue` items carry `assessment_id` for `kind = "assessment"`. `GET /review/patients/{pid}` sections carry `id` (assessment id) and, for `sessions`, a `sessions: [{session_id, number, state, completed_at}]` list.
- `GET /review/assessments/{id}` also returns `label`, `supporting_finding_ids`, `handoff_schema_version`, and `outcome.info_request`.
- `GET /review/sessions/{id}` also returns `state`, `turns`, `next_topics`, `note` (set when a live session was closed by a restart) and `state_patch_status`.
- Retryable provider failures never reach the client as errors during a turn: the worker retries automatically (2 s, 5 s, 10 s, 20 s, then every 30 s, for up to `HAWEN_RECONNECT_MAX_SECONDS`, default 600) and the view carries `reconnecting: true`.

## P1 endpoints (patient)

All need the patient cookie and the `X-Requested-With: hawen` header on non-GET calls.

| Method & path | Body | Result |
|---|---|---|
| `POST /therapy/sessions/{id}/feedback` | `{rating: 1–5, note?: string ≤1000}` | `{saved: true, safety: bool}`. 422 if the session is not complete or the rating is invalid. `TherapyView.feedback` is `{rating, note}` or null |
| `GET /checkins/core10` | – | `{instrument, window, scale: [5 labels, index = score 0–4], items: [{n: 1–10, text}], note}` |
| `POST /checkins` | `{answers: [10 integers 0–4, in item order]}` | `{saved: true, week, safety: bool}`. `safety = true` when item 6 (index 5) is above 0: the UI must open Crisis support. The patient never sees a score |
| `GET /progress` | – | `{weeks_total, current_week, points: [{week, level 0–100, higher = lighter}], milestones: [{key, title, status: "done"|"now"|"next", date?, weeks?, practices_done?, practices_total?}], chips: {week_of, practices_done, trend: string|null}, has_plan, has_checkin, feedback: [{session_number, rating, note, at}], checkins_saved}`. Milestone keys: `assessment`, `plan`, `getting_going`, `understanding`, `building`, `staying_well` |
| `GET /activities` | – | `{categories: [{key, title, blurb, color: mint\|sand\|lilac\|peach\|pink\|aqua, count}]}` (six categories) |
| `GET /activities/{key}` | – | `{key, title, blurb, color, learn: [{id, title, text, minutes}], practices: [{id, title, minutes, steps: [string], done_before}]}` |
| `POST /activities/{id}/complete` | – | `{ok, count}` (id = a practice id) |
| `GET /journal` · `POST /journal` · `DELETE /journal/{id}` | `{title?, body ≤8000, tag?}` | list `{entries: [{id, title, body, tag, at}]}`; create `{id, safety}`; delete `{ok}` |
| `GET /talk` · `POST /talk` | `{text ≤2000}` | `{messages: [{speaker: "guide"|"patient", text}], scripted: true, note, safety?}`. Simple scripted support between sessions; not the therapy AI and not part of the therapy record (say so in the UI) |
| `GET /profile` | – | `{user, prefs: {session_pace: gentle\|balanced\|steady, appearance: light\|dark, country, notifications: {daily_checkin, activity_reminders, session_reminders}, quiet_hours: {start, end}}, trusted_contact: {name, phone, note}\|null}` (prefs and contact are null for clinicians) |
| `PATCH /profile` | any of `{name, prefs: {…partial}}` | updated `GET /profile` shape |
| `PUT /trusted-contact` · `DELETE /trusted-contact` | `{name, phone?, note?}` | `{trusted_contact}` |
| `POST /me/export` | – | the patient's own data as JSON (offer it as a file download) |
| `POST /me/delete` | `{password}` | `{deleted: true}` and the cookie is cleared. 401 `BAD_CREDENTIALS` if the password is wrong |
| `GET /crisis` | – | now also `trusted_contact: {name, phone, note}\|null` when a patient is signed in |

Other additions: `TherapyView.safety_triggered` (true once any message in the session had crisis wording: show Crisis Help once; the therapist still replied and the clinician was told). `GET /home` → `recent_activities: [{id, title, at}]`. Login is rate limited (429 `RATE_LIMITED` after 8 failures in 10 minutes for one email). Replies longer than 4000 characters, or other oversize fields, return 422 `INVALID_INPUT`.

## P1 endpoints (clinician)

| Method & path | Body | Result |
|---|---|---|
| `GET /review/patients/{pid}/progress` | – | `{patient, weeks_total, checkins: [{week, total 0–40, item6, at}], scale: {min, max, note}, feedback: [{session_number, rating, note, at}], engagement: [{week, assigned, done}], activities_completed, safety_flags: [{id, source, detail, at, handled}], decisions: [{decision, note, created_at}], next_step}` |
| `POST /review/patients/{pid}/progress/decision` | `{decision: "approve"\|"escalate", note}` (note required for escalate) | `{decision}` |
| `POST /review/safety/{flag_id}/handled` | – | `{handled: true}` |
| `GET /review/queue` | – | now also `safety_flags: [{id, patient_id, name, source, at}]` (unhandled). Sources: `assessment`, `therapy`, `core10_item6`, `journal`, `feedback`, `talk` |
