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
