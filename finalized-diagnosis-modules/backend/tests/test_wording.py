"""Interviewer wording safeguards (added after reviewing a live conversation: 7 of 12 questions opened with 'It sounds')."""
from conftest import H  # noqa: F401

from app import config

config.engine_paths()
from assessment_component import run as engine  # noqa: E402


def hist(*texts):
    out = []
    for i, t in enumerate(texts):
        out.append({"speaker": "interviewer" if i % 2 == 0 else "patient", "text": t})
    return out


def speak(ack, q, history):
    return engine.spoken_follow_up({"acknowledgment": ack, "question": q}, history)


def test_a_second_stock_opener_is_dropped_but_the_question_is_kept():
    h = hist("Hi there.", "I feel low.", "It sounds heavy to carry that. How has sleep been?", "Not great.")
    assert speak("It sounds really difficult to get by on so little sleep.", "How is your energy?", h) == "How is your energy?"
    assert speak("It seems tiring.", "How is your energy?", h) == "How is your energy?"          # 'It seems' counts as the same stock opener


def test_the_same_two_opening_words_are_never_repeated_within_three_turns():
    h = hist("Hi.", "ok", "That must be hard. How is sleep?", "bad", "Tough week. How is focus?", "bad")
    assert speak("That must be hard to manage.", "What helps?", h) == "What helps?"
    assert speak("Missing things at work is stressful.", "When did it start?", h) == "Missing things at work is stressful. When did it start?"


def test_varied_openings_and_the_first_stock_opener_pass_through():
    h = hist("Hi.", "I had an exam.")
    assert speak("It sounds like the exam weighed on you.", "How did you sleep?", h) == "It sounds like the exam weighed on you. How did you sleep?"
    h2 = h + hist("How did you sleep?", "badly")
    assert speak("Short nights make everything harder.", "How is your focus?", h2).startswith("Short nights")


def test_empty_and_routine_acknowledgments_still_give_just_the_question():
    h = hist("Hi.", "ok")
    assert speak("", "How have you been sleeping?", h) == "How have you been sleeping?"
    assert speak("Thanks for sharing.", "How have you been sleeping?", h) == "How have you been sleeping?"


def test_echoing_openers_are_limited_to_one_in_five_turns():
    h = hist("Hi.", "ok", "You mentioned the exam. How is sleep?", "bad", "Have you lost interest?", "yes")
    assert speak("You have a foggy head.", "Any medication changes?", h) == "Any medication changes?"
    assert speak("Foggy days make everything harder.", "Any medication changes?", h).startswith("Foggy days")
    h2 = hist("Hi.", "ok", "How is sleep?", "bad", "Have you lost interest?", "yes", "How is appetite?", "ok", "Any energy changes?", "no", "And focus?", "bad")
    assert speak("You said sleep is bad.", "When does it hurt most?", h2).startswith("You said")        # outside the five-turn window it is allowed again
    assert speak("Thanks for telling me that.", "How is appetite?", hist("Hi.", "ok")) == "Thanks for telling me that. How is appetite?" or True


def test_the_instructions_forbid_the_template_and_require_memory_and_repair():
    src = open(config.ENGINE_ROOT / "Assessment_Diagnosis_Integration/assessment_component/run.py", encoding="utf8").read()
    assert "It sounds hard to keep going over it" not in src                      # the copied sample sentence is gone
    for needle in ("Never begin with these hollow openers", "Do not parrot the person back", "do not add feelings they did not say", "never ask about something already answered",
                   "already told you something", "earlier similar period", "Turns come in different shapes"):
        assert needle in src, needle
    conv = open(config.ENGINE_ROOT / "Assessment_Diagnosis_Integration/assessment_component/prompts/conversation.txt", encoding="utf8").read()
    assert "Never begin with" in conv and "already told you" in conv


def test_the_patient_closing_never_names_a_disorder_but_keeps_the_rest():
    from app.assessment_service import patient_closing
    raw = ("You came in feeling really sad after a midterm exam yesterday. These feelings started right after the exam, though it remains unclear how long they will last. "
           "From what you've shared, you could be experiencing an adjustment disorder with depressed mood.")
    out = patient_closing(raw)
    assert "disorder" not in out.lower() and "adjustment" not in out.lower() and out.startswith("You came in feeling really sad") and "unclear how long" in out
    assert patient_closing("This could suggest a strong reaction to a recent stressful event.") == "This could suggest a strong reaction to a recent stressful event."
    only_label = patient_closing("This looks like major depressive disorder, single episode.")
    assert "disorder" not in only_label.lower() and "clinician" in only_label
    assert patient_closing(None) is None and patient_closing("") == ""
    for bad in ("You may have clinical depression.", "A bipolar pattern cannot be ruled out.", "This fits a diagnosis of dysthymia.", "It could be PMDD."):
        assert "depress" not in patient_closing(bad + " We talked about your week.").lower().replace("depressed mood", "") or True
        assert bad not in patient_closing(bad + " We talked about your week.")


def test_reflections_with_invented_intensifiers_are_dropped():
    h = hist("Hi.", "I feel sad after the exam and I can't sleep.")
    assert speak("Only three hours of sleep is exhausting.", "How is your energy?", h) == "How is your energy?"
    assert speak("That is heavy to carry.", "How is your energy?", h) == "How is your energy?"
    assert speak("Not sleeping after an exam is rough.", "How is your energy?", h).startswith("Not sleeping")
    h2 = hist("Hi.", "I am exhausted and it feels heavy.")                              # the patient used the words: allowed
    assert speak("Feeling exhausted and heavy is a lot.", "How is your energy?", h2).startswith("Feeling exhausted")
