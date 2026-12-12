HAWEN: PHASE 1 BLUEPRINT (R4) AND AS-BUILT DOCS
=======================================================

START HERE for the engineering dossier: SOFTWARE_DESIGN_DOCUMENT.pdf (also .md and .html): requirements, use cases, architecture, UML,
ERD, permissions, security, tests, operations, risks and the bill of materials.

Changing the key, vendor or model: SWITCHING_PROVIDERS.md.

As-built docs (read these for what was actually built): INTEGRATION_PREFLIGHT.md, IMPLEMENTATION_STATUS.md,
BUILD_ARCHITECTURE.md, API_CONTRACT.md, DEMO_SCRIPT.md, DEPLOYMENT.md, RESUME.md. screenshots/ holds the screens of the built app.

Phase 1 design: open APP_APPROVAL_SPEC.md (VS Code, GitHub, or any Markdown viewer).
Keep this folder together. The spec loads its pictures from the "visuals" folder.

MAIN DOCUMENT
-------------
APP_APPROVAL_SPEC.md
  The full blueprint, for everyone to review before coding starts.
  §2  What was tested in the current AI package, and the results
  §2.1 What the older treatment + therapy code does, and what it means for the app
  §3  Figma status (verified from the exported PDF; Figma itself never edited)
  §4  Roles and permissions: patient, clinician, admin
  §5  Screens: the 25 Figma frames, the added states, what powers each feature,
      the patient-facing result wording, and the UX rules
  §6  System architecture
  §7  Assessment interface v1: the fixed contract between app and AI engine
  §7.9 Treatment-plan and therapy interfaces
  §8  API endpoints
  §9  Database / storage design
  §10 How the newer AI engine replaces the current one
  §11 Contract tests: 18 assessment + 10 plan/therapy
  §12 20 acceptance checks ("done" criteria)
  §13 Demo scope options A (≈4–5 h) and B (≈12–16 h)
  §14 OPEN DECISIONS: the team needs to answer these (D1–D14)

VISUALS
-------
visuals/figma/      The 25 screens from our Figma (design of record)
  01–18  Patient: sign-in, sign up, assessment intro, assessment chat, results,
         treatment plan, home (2), therapy hub, therapy session, feedback,
         CORE-10 check-in, progress, activities, journal, profile, crisis support
  19–25  Clinician: review queue, patients, case overview, assessment review,
         treatment plan review, progress & feedback, profile

visuals/added/      Screens the Figma didn't cover, drawn in the same style
  m01  Home on the first visit (no assessment yet)
  m02  Home with a paused assessment (resume)
  m03  Assessment: AI thinking, answer saved
  m04  Assessment: slow connection, reconnecting automatically (no retry button)
  m05  End early sheet (everything is saved automatically, so no Pause button)
  m06  Safety screen when crisis wording is typed (message not sent to the AI)
  m07  Results when stopped early / not enough information
  m08  Clinician: patient-reported evidence detail
  m09  Shaping your plan (plan being prepared)
  m10  Plan, session by session (real plan structure: week focus + homework)
  m11  Preparing a therapy session (picking up from last time)
  m12  Therapy session with agenda steps
  m13  Session summary: focus, practice this week, next time
  m14  Activity category with learn cards and practices
  m15  Home showing this week's practice
  m16  Progress: growth roadmap drawn as a line graph (weekly points, milestone pins)
  m17  Talk it through, between sessions (lower priority, built last)
  m18  Clinician: full AI plan as generated
  m19  Clinician: therapy session detail
  d01–d05  Desktop: patient home, assessment chat, clinician queue,
           clinician assessment review, growth roadmap

visuals/diagram_01…05   Architecture, one reply turn, conversation states,
                        database tables, switching AI engines
visuals/src/            Editable sources for added screens and diagrams (optional)

All names and conversations in the mockups are SAMPLE DATA.
