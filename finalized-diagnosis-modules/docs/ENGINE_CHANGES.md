# Changes made to the vendored engine (everything else in `engine/` is unmodified)

All changes are marked with `hawen:` in the code and are covered by `backend/tests/test_wording.py`. The pre-change code is preserved in `~/hawen_nancy_version/`.

## 2026-12-09: interviewer wording (found by reviewing a real conversation)

**Observed:** in a 13-answer live interview, 7 of 12 questions began "It sounds…", most questions opened with an acknowledgment, the interviewer added feelings the patient never expressed ("overwhelming", "heavy"), asked when the symptoms began after the patient had said "yesterday" twice, ignored the patient's "i just told u", and skipped a follow-up on "sometimes in the past".

**Cause:** `assessment_component/run.py` (the `responsive_followups` instruction block) quoted the sample sentence "It sounds hard to keep going over it" and asked for an acknowledgment after every personal reply; the model copied the sample.

| File | Change |
|---|---|
| `run.py`, `responsive_followups` block | removed the sample sentence; acknowledgments are optional and skipped after short or factual answers; vary openings; avoid "It sounds" and "It seems" (at most once per interview); use the patient's own words and add no feeling words; never ask for something already told (a phrase like "yesterday" answers when it began); if the patient says they already told you, acknowledge that honestly and ask something new; follow up on "sometimes in the past" |
| `run.py`, combined-planner wording instruction | same variety and fidelity rules (the phrase "follow their lead", asserted by a package test, is kept) |
| `run.py`, extraction instruction | a relative onset ("yesterday", "since the exam") marks timing as answered; prefer one follow-up on an earlier similar period |
| `run.py`, `spoken_follow_up` plus new `repeats_opening` | **code safety net:** an acknowledgment is dropped (the question is kept) if it opens with the same two words as one of the last three interviewer turns, or is a second "It sounds / It seems / That sounds" |
| `prompts/conversation.txt` | same rules for the non-optimised path |

Engine tests after the change: assessment package 7/7; seam tests unchanged (run `python -m unittest discover -s integration` from `engine/`).
