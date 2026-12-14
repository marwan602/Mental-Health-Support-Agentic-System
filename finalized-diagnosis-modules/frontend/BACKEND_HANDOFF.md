# Haven frontend handoff

## Run the frontend

Serve the `dist/` directory with a static HTTP server. It contains the HTML, CSS, JavaScript, and image assets. There is no frontend build step. Haven uses hash-based routes, so routes work on static hosting.

## Demo walkthrough

1. Create a fictional account through **Sign in / Sign up**. Use the shared demo password shown on the page.
2. Open **Assessment**. Use the default provisional scenario or choose an alternative under **Try a different demo scenario**. Pause and resume to verify the saved replies.
3. Submit the assessment. Open **Profile → Clinician workspace → Shared demo cases** and select the matching account.
4. Request a clarification. Switch to **Patient view → Results → Answer follow-up** and respond. The original assessment remains visible alongside the new version.
5. Reopen the shared case. Select **Proceed with a plan**, record a rationale, and approve and share the plan. Check the approved version under **Patient view → My plan**.
6. Schedule, start, and complete a session under **Therapy**. Submit feedback and a CORE-10 check-in, then verify both records in the clinician’s same shared case.
7. Open a plan revision. The patient’s previous approved plan stays active while the new draft is in review.

The current workflow lives in the browser. The demo uses fictional scenario outcomes, which are selected explicitly. It performs no clinical inference.

## Integration boundary

`dist/workflow.js` exports `createWorkflow(transport)` and `createHttpWorkflowTransport(base, fetcher)`. The application currently creates the default local workflow. The HTTP transport is an integration option once the backend serves these endpoints or an adapter maps them to existing routes.

| Method | Endpoint | Contract |
| --- | --- | --- |
| GET | /api/workflow/cases | Returns the case records visible to the authenticated user. The frontend hydrates its read cache through `refresh()`. |
| POST | /api/workflow/cases/:id/commands | Accepts `{ command, payload }` and returns the updated readable case. A successful deletion returns 204. Validation failures return an appropriate status and a safe `message`. |

A case record contains `id`, `name`, `assessment`, `plan`, and `events`. Assessment tracks status, dated replies, history versions, any open clarification, and a review decision. Plans distinguish an editable `draft` from an `active` approved version. Progress events have a stable ID, type, timestamp, and optional detail, score, or session number. See the default reducer for the payload keys and transitions used by these screens.

| Workflow area | Frontend commands |
| --- | --- |
| Assessment | `start`, `save-reply`, `pause`, `submit-assessment`, `request-information`, `reply-to-request`, `review-assessment` |
| Treatment plans | `review-plan`, `revise-plan` |
| Therapy and progress | `session-booked`, `session-cancelled`, `session-completed`, `feedback`, `checkin`, `change-report`, `review-progress` |

**UI modules:** `app.js` owns navigation and account/journey state, `journey.js` owns patient account and therapy screens, `handoff.js` owns the shared-case UI, and `workspace.js` owns journal, activities, settings, crisis help, and clinician navigation.

## Backend responsibilities

- Replace the demo account switcher with production authentication, server-derived identity, and authorization on every patient and clinician operation. Case identifiers and labels in the browser are display data.
- Replace the initial assessment scenario selection and scripted replies with the assessment service. Return structured outcomes and evidence; validate outcomes and persist versions on the server.
- Use the database as the source of truth for patient progress, replies, appointments, feedback, journal, settings, and CORE-10 submissions. The patient’s booked session and completed-session counter are currently recorded locally in addition to the shared case timeline.
- Enforce plan authorization and atomic version updates in the backend. Real reminders, availability checks, clinical records, and clinician escalations require service integrations.
- Review the product's clinical validation, crisis policy, privacy, and retention before using real patient data.
