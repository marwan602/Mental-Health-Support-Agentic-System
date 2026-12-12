# hawen demo script

Start: `./run.sh` then open http://127.0.0.1:8000. Accounts: patient = sign up with any name, an email, a password (8+ characters with a letter and a number) and an age of 18 or more; clinician = `clinician@hawen.demo` / `Clinician-demo-1`.

Check which mode you are in first: open http://127.0.0.1:8000/api/health. `modes` shows `fixture` (scripted stand-ins, no keys) or `live` (real AI). In live mode `missing_keys` must be empty for all three modules.

## Part 1: the patient (about 10 minutes live, 3 minutes in fixture mode)

| Step | Do | You should see | Module |
|---|---|---|---|
| 1 | Welcome → Continue with Email → Create account | account created, you land on Home | – |
| 2 | Home → Start Mental Health Assessment → Start | the interviewer's opening question | 1 Assessment |
| 3 | Answer 5–6 questions in your own words, for example: "I've felt low for about three weeks", "I've been putting things off", "I wake up early and feel tired", "I stopped going to football" | each answer shows Saved ✓, then a thinking indicator, then the next question; header says "Saved automatically ✓ · End early" | 1 |
| 4 | Close the browser tab mid-way and reopen the site, sign in | Home says "Continue where you left off" and the same question is waiting | 1 (saving) |
| 5 | Finish the interview | Assessment Results: a gentle category, the closing text, "not a confirmed clinical diagnosis" | 1 → 2 |
| 6 | Explore my Treatment plan | "Shaping your plan" (about a minute live), then your goal, objectives, and the plan session by session | 2 Treatment plan |
| 7 | Therapy → Start session | "Settling in" while the agenda is prepared (30–60 s live), then the session chat with agenda steps | 3 Therapy |
| 8 | Chat for 4–6 turns | the guide replies each time; the step label moves Check-in → Agenda → Practice → Wrap-up | 3 |
| 9 | End session (or let it close itself) | summary: focus, your practice for the week, next time | 3 |
| 10 | Home | this week's practice is on Home and can be ticked off | 3 → state |

Safety check (any time in the assessment): type a message containing the word "suicide". The safety screen opens with the Egypt numbers (123, 16328); the message is not sent or saved. Crisis Help (top right) opens the same resources from any patient page.

### Part 1b: the rest of the patient app (about 5 minutes)

| Step | Do | You should see |
|---|---|---|
| 11 | After the session summary tap Continue | Session feedback: pick 1–5, add a note, then "Save feedback & begin Progress Evaluation" |
| 12 | Answer the ten check-in questions (two steps of five) and Submit | a calm thank-you; no score is shown anywhere |
| 13 | Progress tab | the growth roadmap: a road drawn as a line graph with a point for each check-in week, pins for the plan's phases, "You are here", and chips such as "Week 2 of 12" |
| 14 | Activities → Cognitive Behavioral Therapy | Learn cards (from the therapy library) and guided practices to mark as done |
| 15 | Journal → New entry | the entry is saved and listed; deleting it asks for confirmation |
| 16 | Profile → Appearance → Dark | the whole app switches to the dark theme; add a Trusted person and see them on the Crisis page |
| 17 | Therapy tab → Talk it through | a simple scripted support chat (labelled as not the therapy AI) |

## Part 2: the clinician (5 minutes)

| Step | Do | You should see |
|---|---|---|
| 1 | Sign in as the clinician | Review queue: the patient's assessment findings and treatment plan are due |
| 2 | Open the assessment | provisional label, alternatives, limits, evidence quotes with message references; tapping a reference highlights that message in the transcript |
| 3 | Choose Agree, write a note, Record review | saved; the queue count drops |
| 4 | Open the treatment plan | the full plan (with the diagnosis the patient never sees); try Approve with an empty rationale: it is refused; add a rationale and approve |
| 5 | Case overview → Therapy session | goal, agenda, what was recorded (thoughts, practice, coping), transcript |

### Part 2b: clinician follow-up
Open the patient's **Progress & feedback**: the CORE-10 line chart with the scale note, the session feedback, activity engagement, any safety flags (try typing "I want to die" in a journal entry, then look at the queue's Safety flags card and tap Mark handled), and Approve Progress or Escalate (a note is required to escalate).

## Part 3: branches worth showing

- **End early:** a new patient answers once, taps End early, End now. Results say "Not enough to go on yet" and no plan is created (the clinician still sees the case).
- **Slow provider:** in live mode a slow turn shows "Still working on it" with no button; the app keeps reconnecting and the answer is never lost.
- **Restart:** stop the app (Ctrl+C), run `./run.sh` again: the same people, answers, plan and sessions are still there.

## Live mode checklist (once keys are added)

1. Copy `.env.example` to `.env`, paste `GOOGLE_API_KEY` and `NVIDIA_API_KEY`, set `HAWEN_MODE=live`.
2. `./run.sh`, open `/api/health`: all three `missing_keys` lists are empty.
3. `cd backend && HAWEN_TEST_LIVE=1 ../.venv/bin/python -m pytest tests/test_contract_assessment.py -q` (runs the 11 assessment contract tests against Gemini).
4. Walk Part 1 and Part 2 once with a fictional patient before presenting.
