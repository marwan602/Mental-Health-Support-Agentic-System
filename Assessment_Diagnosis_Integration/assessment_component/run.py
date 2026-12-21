"""Run the Part 1 adaptive interview with no external knowledge."""
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic, perf_counter


from .coverage import TOPICS, REPORTED, TERMINAL, eligible_topics
from .harness.providers import (
    ChatClient, GeminiNativeClient, InteractiveDeadlineExceeded, LLMCaller, ProviderError,
    QuotaExhausted, Response, ResponseCache, gemini_http_timing, interactive_deadline, remaining_interactive_time,
)
from .harness.runlog import EventLog
from .harness.util import ROOT, dump_json, load_json, sha256_obj, write_text_atomically
from .handoff import CARE_FIELDS, PROTOCOL, build_handoff, checked_context, empty_notes
from .participation import participation_action


EXCLUDED_TOPICS = re.compile(
    r"\b(?:phq[- ]?[29]|gad[- ]?[27]|questionnaire|suicid\w*|self[- ]?(?:harm|injur\w*)|"
    r"kill yourself|end(?:ing)? your life|hurt(?:ing)? yourself|wish(?:ing)? to die|better off dead)\b",
    re.I,
)
BARE_UNKNOWN = re.compile(r"(?:i (?:do not|don't) (?:know|remember)|i(?: am|'m) not sure|no idea|not sure)[.!]?", re.I)
BARE_DECLINE = re.compile(
    r"(?:i(?:'d| would) (?:rather not|prefer not to)(?: (?:answer|say|talk about|discuss)(?: (?:it|that|this))?)?|"
    r"i (?:(?:don't|do not) want to|prefer not to) (?:answer|discuss|talk about)(?: (?:it|this|that)(?: question)?)?|"
    r"(?:please |can we |let's )?skip(?: (?:it|that|this|this question|that question))?)(?: please)?[.!?]?", re.I)
BARE_STOP = re.compile(
    r"(?:please )?(?:(?:(?:i (?:want|need|would like) to|can we|could we|let's) )?"
    r"(?:stop|end (?:the|this) (?:interview|conversation))"
    r"(?: (?:here|now|for today))?|i (?:don't|do not) want to continue(?: (?:now|today))?)"
    r"(?:[ ,]+please)?[.!?]?", re.I,
)
EXPLICIT_DURATION = re.compile(
    r"\b(?:for (?:the (?:past|last) )?|over the (?:past|last) )"
    r"(?:(?:a|an|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\d+) )?"
    r"(?:hours?|days?|weeks?|months?|years?)\b", re.I,
)


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def opening_message(template, patient_name):
    first_name = patient_name.split()[0] if nonempty(patient_name) else ""
    return template.format(greeting=f"Hi {first_name}" if first_name else "Hi")


def ids_valid(value, known):
    return isinstance(value, list) and all(isinstance(item, str) and item in known for item in value)


def fields(obj, expected):
    if not isinstance(obj, dict) or set(obj) != set(expected.split()):
        raise ValueError(f"Expected exactly these fields: {expected}")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def patient_summary(parts):
    order = ("experience", "meaning", "impression")
    fields(parts, " ".join(order))
    require(all(nonempty(parts[key]) for key in order),
            "Include the person's experience, its significance and the tentative conclusion.")
    return " ".join(parts[key].strip() for key in order)


CYCLE_GAP = re.compile(r"\b(?:menstr\w*|premenstr\w*|PMDD)\b", re.I)


def in_scope_gaps(gaps, coverage):
    return [gap for gap in gaps if not EXCLUDED_TOPICS.search(gap)
            and ("cycle_pattern" in coverage or not CYCLE_GAP.search(gap))]


def check_final_review(review, history, items, gaps, coverage):
    fields(review, "summary source_turns omit_item_indices material_gaps")
    patient_summary(review["summary"])
    sources = review["source_turns"]
    fields(sources, "experience meaning")
    patient_ids = {t["message_id"] for t in history if t["speaker"] == "patient"}
    for ids in sources.values():
        require(ids_valid(ids, patient_ids) and len(ids) > 0, "Cite patient turns for both experience and meaning.")
    omit = review["omit_item_indices"]
    require(isinstance(omit, list) and all(type(i) is int and 0 <= i < len(items) for i in omit),
            "Use zero-based indices of the supplied care items.")
    material = review["material_gaps"]
    require(isinstance(material, list), "Return an array of material gaps, or [].")
    seen = set()
    for row in material:
        fields(row, "index topic message_id quote why_it_matters")
        idx = row["index"]
        require(type(idx) is int and 0 <= idx < len(gaps) and idx not in seen, "Select distinct existing gap indices.")
        seen.add(idx)
        require(row["topic"] in TOPICS and nonempty(row["why_it_matters"]), "Identify a real topic and the decision this gap affects.")
        require(row["message_id"] in patient_ids and nonempty(row["quote"]) and
                any(t["message_id"] == row["message_id"] and row["quote"] in t["text"] for t in history),
                "Use an exact supporting patient quotation from the specified turn.")
        conditional = row["topic"] == "cycle_pattern" or CYCLE_GAP.search(gaps[idx])
        if conditional:
            require("cycle_pattern" in coverage, "Omit the menstrual branch when the interview never opened it.")


def check_reflection(text, sources):
    """Catch recurrent changes of meaning before delivery, allowing neutral questions."""
    text = text.casefold().replace("’", "'")
    sources = " ".join(sources).casefold().replace("’", "'")
    memory = r"\b(?:memory|amnesia|memory loss|(?:unable to|can't|cannot|couldn't) (?:recall|remember)|forget\w*|forgot\w*)\b"
    if re.search(memory, text):
        require(re.search(memory, sources) or re.search(r"\b(?:remember|recall)\w*\b", sources),
                "The patient did not describe a memory problem. Reflect their experience without introducing memory loss.")
    absolute = r"\b(?:constant(?:ly)?|all the time|every single day|always|nonstop|never lets up)\b"
    if re.search(absolute, text):
        require(re.search(absolute, sources) or re.search(r"\b(?:every day|each day|without (?:any )?break|never stops)\b", sources),
                "Avoid introducing an absolute frequency. Use the patient's frequency or omit it.")


def check_impression(text):
    require(not re.search(r"\b(?:rather than|without|not (?:a|an))\s+(?:(?:a|an)\s+)?(?:depression|depressive|anxiety disorder)\b", text, re.I),
            "Describe what the history supports. Avoid unqualified comparisons that dismiss a disorder.")


ROUTINE_THANKS = re.compile(
    r"(?:thanks|thank you)(?: (?:so much|very much))?"
    r"(?: for (?:sharing|clarifying|explaining|describing|telling me|letting me know)"
    r"(?: (?:that|this|it|more|that pattern|the pattern))?"
    r"(?: (?:with me|so clearly|about (?:your |the |those )?[\w -]+))?)?[.!]?", re.I)


STOCK_OPENERS = ("it sounds", "it seems", "that sounds", "it makes", "i hear", "thank you", "thanks for")
ECHO_OPENERS = ("you mentioned", "you said", "you have", "you had", "you find", "you feel", "you are", "you were", "you re")


def _first_words(text, n=2):
    return " ".join(re.sub(r"[^\w' ]+", " ", text.casefold().replace("\u2019", "'")).split()[:n])


AMPLIFIERS = re.compile(r"\b(?:overwhelm\w*|heavy|heavier|exhaust\w*|drain\w*|devastat\w*|crush\w*|unbearable|awful|terrible|dreadful|miserable|painful|tough|brutal)\b", re.I)


def invents_feeling(acknowledgment, history):
    """hawen: true when the reflection uses an intensifying feeling word that no patient message contains."""
    said = " ".join(m["text"] for m in history if m["speaker"] == "patient").casefold()
    return any(w.group(0).casefold() not in said for w in AMPLIFIERS.finditer(acknowledgment.replace("\u2019", "'")))


def repeats_opening(acknowledgment, history):
    """hawen: true when this acknowledgment would open like one of the last three interviewer turns, or would be a second stock opener."""
    opening = _first_words(acknowledgment)
    said = [m["text"] for m in history if m["speaker"] == "interviewer"]
    if any(_first_words(t) == opening for t in said[-3:]):
        return True
    if opening in STOCK_OPENERS and any(_first_words(t) in STOCK_OPENERS for t in said):
        return True
    return opening in ECHO_OPENERS and any(_first_words(t) in ECHO_OPENERS for t in said[-5:])


def spoken_follow_up(reply, history):
    question = reply["question"].strip()
    acknowledgment = reply["acknowledgment"].strip()
    if not acknowledgment or ROUTINE_THANKS.fullmatch(acknowledgment) or re.search(r"\bnoted[.!]?$", acknowledgment, re.I):
        return question
    last_turn = next((m["text"] for m in reversed(history) if m["speaker"] == "interviewer"), "")
    if last_turn.casefold().startswith(acknowledgment.casefold() + " "):
        return question
    if repeats_opening(acknowledgment, history) or invents_feeling(acknowledgment, history):
        return question
    return acknowledgment + " " + question


def validate_follow_up(reply, target_id, history, listening_quote=None, *, optional_acknowledgment=False):
    fields(reply, "status acknowledgment question target_id")
    require(reply["target_id"] == target_id, "Copy the selected target_id.")
    acknowledgment, question = reply["acknowledgment"], reply["question"]
    if reply["status"] == "return_to_planner":
        require(acknowledgment == question == "", "Leave both spoken fields empty on an internal return.")
        return
    require(reply["status"] == "send" and isinstance(acknowledgment, str) and nonempty(question),
            "Use send with an optional acknowledgment and one question.")
    latest = next((m["text"] for m in reversed(history) if m["speaker"] == "patient"), "")
    try:
        check_reflection(acknowledgment, [latest])
        require(not re.search(r"[?؟]|[.!]\s+\S", acknowledgment.strip()),
                "Use one short acknowledgment with no question.")
        require(not EXCLUDED_TOPICS.search(acknowledgment), "Keep the acknowledgment in scope.")
    except ValueError:
        if not optional_acknowledgment or listening_quote is not None:
            raise
        reply["acknowledgment"] = ""
    if re.match(r"^(?:you|your|since you|given (?:your|that you)|when you)\b", question, re.I):
        check_reflection(question, [m["text"] for m in history if m["speaker"] == "patient"])
    require(len(question.split()) <= 25 and question.strip().endswith("?") and question.count("?") == 1,
            "Ask one short question of at most 25 words.")
    require(not re.search(r"\b(?:and|or)\s+(?:when|where|why|who|what|how)\s+(?:did|do|does|is|was|were|are|has|have|can|would)\b", question, re.I),
            "Choose one detail. Ask the first relevant question and leave the second for later.")
    if listening_quote is not None:
        require(spoken_follow_up(reply, history) != question.strip() and
                not re.fullmatch(r"(?:yeah|okay|ok|i (?:see|understand|get (?:you|it)))[.!]?", acknowledgment.strip(), re.I),
                "Respond briefly to the experience in target.listening_quote before asking. Write it in your own words.")
    require(not re.search(r"[.!]\s+\S", question.strip()),
            "Place the acknowledgment in its own field. Start the question directly.")
    require(not re.match(r"(?:thanks|thank you)\b", question.strip(), re.I),
            "Begin with the actual question. Leave routine thanks out.")
    require(not EXCLUDED_TOPICS.search(question), "Use an in-scope follow-up.")
    earlier = [m["text"].strip().casefold() for m in history if m["speaker"] == "interviewer"]
    ending = question.strip().casefold()
    require(all(line != ending and not line.endswith(" " + ending) for line in earlier),
            "The same question has already been asked.")


def save_dialogue(folder, history):
    dump_json(folder / "transcript.json", history)
    lines = [f"# {folder.name}", ""]
    questions = answers = 0
    for row in history:
        if row["kind"] == "closing":
            label = "Closing"
        elif row["kind"] == "assessment_summary":
            label = "Assessment summary"
        elif row["speaker"] == "interviewer":
            questions += 1
            label = f"Question {questions}"
        else:
            answers += 1
            label = f"Answer {answers}"
        lines.extend((f"## {label}", "", row["text"], ""))
    write_text_atomically(folder / "conversation_qa.md", "\n".join(lines))


class MockClient:
    """Deterministic responses for a local wiring check."""

    def complete_role(self, role, messages, params, context):
        if role == "care_context":
            return Response(text=json.dumps(empty_notes()), model_returned="mock", finish_reason="stop")
        if role == "final_review":
            first = next(t["message_id"] for t in context["history"] if t["speaker"] == "patient")
            output = {"summary":context["synthesis"]["summary"], "source_turns":{"experience":[first],"meaning":[first]},
                      "omit_item_indices":[], "material_gaps":[]}
            return Response(text=json.dumps(output), model_returned="mock", finish_reason="stop")
        outputs = {
            "extractor": {"updates": [{
                "topic": "opening concern (offline fixture)", "status": "unclear", "time_reference": None,
                "attributes": {}, "quote": context["history"][-1]["text"],
                "message_id": context.get("latest_patient_message_id"), "context_message_ids": [],
                "related_finding_id": None,
            }], "coverage_updates": [], "reply_route": "engaged", "stop_quote": None},
            "planner": {"action": "ask",
                        "topic": context.get("eligible_topics", ["daily_impact"])[0],
                        "listening_quote": None,
                        "information_goal": "Clarify the selected topic.",
                        "reason": "Local wiring check.", "evidence_ids": []},
            "conversation": {"status": "send",
                             "acknowledgment": "", "question": "How has feeling low affected your day-to-day life?",
                             "target_id": (context.get("target") or {}).get("target_id")},
            "synthesis": {"summary": {"experience":"We talked about how things have been for you.",
                                     "meaning":"Some details are still unclear.",
                                     "impression":"There isn't enough information yet to tell what might explain this."},
                          "provisional_label": "INSUFFICIENT_INFORMATION", "rationale":"Offline wiring example.", "supporting_finding_ids": [],
                          "alternatives": [], "missing_information": ["Daily impact remains unclear."]},
        }
        if role == "planner" and len(context["evidence"]) >= 2:
            outputs[role] = {"action":"finish","topic":None,"information_goal":None,"listening_quote":None,"reason":"Offline early-finish exercise.","evidence_ids":[context["evidence"][0]["finding_id"]]}
        if role == "extractor" and len(context["history"]) > 2:
            outputs[role]["updates"][0].update(topic="work impact", time_reference=None)
        if role == "extractor":
            topic = context.get("pending_topic") or "mood"
            outputs[role]["coverage_updates"] = [{"topic": topic, "status": "answered",
                                                  "quote": context["history"][-1]["text"]}]
        if role == "conversation" and context["stage"] == "follow_up":
            topic = context["target"]["topic"].replace("_", " ")
            wording = f"Could you tell me more about {topic}?"
            if any(turn["text"] == wording for turn in context["history"]):
                wording = f"What would you like me to understand about {topic}?"
            outputs[role]["question"] = wording
        return Response(text=json.dumps(outputs[role]), model_returned="mock", finish_reason="stop")


def build_client(cfg, model, mock):
    if cfg.get("structured_gemini") and not mock:
        from .gemini_profile import build_structured_client
        return build_structured_client(cfg, model, mock)
    if mock:
        return MockClient()
    provider = cfg["providers"][model["provider"]]
    cls = GeminiNativeClient if provider.get("api_style") == "gemini_native" else ChatClient
    return cls(provider, model)


class AwaitingReply(Exception):
    """The host application must supply the next fictional reply."""


REPLAY_MISMATCH = "Replay differs from the saved dialogue. Review the archived attempt."


def interview(folder, name, replies, cfg, assessor, prompts, model, mock, on_finalizing=None, committed=None):
    timeout = cfg.get("interactive_timeout_s")
    turn_deadline = monotonic() + timeout if timeout is not None and not mock else None
    folder.mkdir(parents=True, exist_ok=True)
    prior = load_json(folder / "transcript.json") if (folder / "transcript.json").is_file() else []
    committed = committed or []
    if cfg.get("recover_displayed_prefix"):
        prior = committed
    elif committed:
        prior = committed + prior[len(committed):]
    history, evidence, asked, decisions = [], [], [], []
    restored_wording = set()
    coverage = {}
    unrelated_streak = 0
    proposed_plan = None
    bare_stop_only = False
    sparse_summary = None
    label_ids = {label["label_id"] for label in cfg["allowed_labels"]}
    scope = {"population": "Fictional adults aged 18 and older", "possible_formulations":cfg["allowed_labels"]}
    from uuid import uuid4
    log = EventLog(folder / f"events_{uuid4().hex}.jsonl")
    cache = ResponseCache(folder / "interviewer_responses.jsonl")
    params = {"temperature":model["temperature"], "max_tokens":model["max_tokens"],
              "seed":cfg["seed"] if model.get("send_seed", True) else None}
    caller = LLMCaller(assessor, model, log, cache, params)
    fast_caller = None
    fast_model = cfg.get("fast_interviewer")
    if fast_model and not mock:
        fast_caller = LLMCaller(build_client(cfg, fast_model, mock), fast_model, log, cache,
                                {**params, "max_tokens": fast_model["max_tokens"]}, max_repairs=0)
    previous = load_json(folder / "status.json") if (folder / "status.json").is_file() else {}
    status = {"state": "running", "mock": mock, "case": folder.name, "model": model["model_id"],
              "started": previous.get("started", datetime.now(timezone.utc).isoformat())}
    dump_json(folder / "status.json", status)

    def add(speaker, text, kind):
        row = {"message_id": f"m{len(history)+1:04}", "speaker": speaker, "text": text, "kind": kind}
        index = len(history)
        if index < len(committed) and speaker == "interviewer":
            displayed = committed[index]
        elif (not mock and kind == "follow_up" and index < len(prior)
              and prior[index]["kind"] == "follow_up"):
            # The live provider may regenerate different wording for a question
            # already shown. Keep that question attached to the patient's reply.
            displayed = prior[index]
        else:
            displayed = None
        if displayed is not None:
            require(all(row[key] == displayed[key] for key in ("message_id", "speaker", "kind")),
                    REPLAY_MISMATCH)
            if row["text"] != displayed["text"]:
                restored_wording.add(row["message_id"])
                log.write("displayed_wording_restored", message_id=row["message_id"])
                row = displayed
        require(index >= len(prior) or row == prior[index], REPLAY_MISMATCH)
        history.append(row)
        log.write("message", **row)
        if len(history) >= len(prior):
            save_dialogue(folder, history)
        return row

    def call(role, payload, check, *, alternate_caller=None):
        guarded = not mock and (cfg.get("structured_gemini") or turn_deadline is not None) and role in (
            "opening_followup", "extractor", "planner", "conversation",
        )
        if role == "opening_followup":
            system = """You are the joint evidence extractor and follow-up writer for a fictional adult interview.
Read the latest patient reply. The interviewer message supplies context but is not evidence.
Return exactly this JSON structure. Angle brackets describe values, never output the placeholders.
{
  "extraction": {
    "updates": [{"topic":"<one reported fact>", "status":"reported_present", "time_reference":null,
      "attributes":{}, "quote":"<verbatim excerpt>", "message_id":"<latest patient ID>",
      "context_message_ids":[], "related_finding_id":null}],
    "coverage_updates": [{"topic":"<supplied topic ID>", "status":"partial", "quote":"<verbatim excerpt>"}],
    "reply_route":"engaged", "stop_quote":null
  },
  "plan": {
    "action":"ask", "topic":"<eligible topic ID>", "information_goal":"<one missing detail>",
    "listening_quote":null, "reason":"<why this detail matters>", "evidence_ids":[],
    "wording":{"acknowledgment":"", "question":"<one short question?>"}
  }
}
Give a separate update for each distinct reported symptom, timing, consequence or context detail.
When the patient reports both a difficulty and its effect on a daily activity, record the difficulty
and the concrete effect separately. Preserve explicit links, uncertainty, denials and stated times.
Use reported_absent for a denial or unclear for uncertainty. Do not fill unknown attributes.
Set time_reference to null by default. Copy a time phrase only when the same finding's quote
explicitly says when or for how long the fact occurred. For example, "since Tuesday" is timing.
A count of missed meetings, or an effect on work, is not timing. Do not carry a time phrase
from a different fact into another finding.
Use exact patient excerpts, including punctuation and contractions when present in the excerpt.
Use empty arrays when no evidence or coverage applies. Record each relevant coverage topic at most once.
Every coverage_updates status must be exactly one of: answered, partial, unknown, declined.
Use answered for a useful answer, partial for an unresolved material detail, unknown or declined only
when explicitly stated about that topic. Leave other topics unmarked. Use unrelated only for a clear
digression with no participation preference or evidence, and leave extraction arrays empty for it.
For an explicit request to end the interview, set stop_quote to the exact request and plan to null.
Otherwise pick an eligible topic still unresolved after the proposed coverage updates. If the person
asks to talk about something, follow their lead with one relevant question about that subject. Use
what the person just described to choose a specific missing detail. For a reported duration, ask about something still
unknown, such as frequency or course. For a reported impact, ask for a concrete example if it is missing.
Mark timing as answered when the person gives any onset or duration, including relative phrases such as
"yesterday", "since the exam" or "for a few weeks"; do not ask about it again.
If the person says an earlier similar period happened ("sometimes in the past"), prefer one follow-up about it next.
Use evidence IDs f0001, f0002, etc. in extraction order to cite relevant updates.
Keep listening_quote null. When the person shares a meaningful difficulty, acknowledge one concrete detail before shifting topics. Keep the acknowledgment brief and omit it when the question itself naturally shows that you listened or the answer was routine. Do not infer loss, cause, severity, or an emotion. Treat a correction as replacing the earlier fact. If a newly disclosed fact could materially change the assessment, clarify one missing aspect of it before moving to a routine topic, within the allowed planner targets. Distinguish onset, duration, frequency and daily impact. Ask only for the aspect that is missing and avoid broad restarts like asking about overall mood after it was already described. If a prior episode is mentioned, clarify the specific change they reported without labeling it. Use recent wording as a check against recycling question openings. Follow the existing participation and safety routing. If the person misses someone, acknowledge the detail they actually shared;
do not infer a death, a permanent separation, or ownership of a place. After a new disclosure about
what is getting harder, prefer a relevant follow-up about that change. For a difficult or personally meaningful reply, use acknowledgment for one
brief response grounded in one detail the person actually gave. If they say they already answered,
acknowledge the oversight briefly and use the earlier answer. Use corrections as stated. Compare
the meaning of the question with the history and ask about a distinct unresolved detail. Avoid
guessing their feelings or agreeing with harsh self-judgments. A short factual answer can go straight to the question. Use everyday words and ask
one natural question of at most 25 words
with exactly one question mark. Avoid question lists, clinical labels, questionnaires and safety screening.
"""
        else:
            system = prompts[role]
        if role == "synthesis" and cfg.get("compact_synthesis"):
            system += "\nOmitted coverage topics are unresolved. Omitted optional finding fields are null or empty."
        if role == "synthesis" and bare_stop_only:
            system += (
                "\nThe controller determined that the interview ended on a bare stop after one "
                "brief substantive reply and limited coverage. Use INSUFFICIENT_INFORMATION. "
                "Cite the reported symptoms and effects and state what remains unknown."
            )
        if cfg.get("grounded_fast_final") and role == "synthesis":
            system += (
                "\nSelect the label before drafting the summary. A brief interview with one or two "
                "symptoms, even when one is low mood or low interest and work is affected, does not "
                "establish a major depressive episode. Duration and impairment alone cannot replace "
                "a supported symptom pattern. Select INSUFFICIENT_INFORMATION when information is too "
                "limited to distinguish explanations. Cite the primary symptom and any supported impact "
                "or timing even for that label. Preserve reported timing without adding frequency. "
                "A request to stop conveys only the person's choice to end the interview."
            )
        if cfg.get("grounded_fast_final") and role == "final_review":
            system += (
                "\nAddress the patient as 'you'. Preserve the main symptom, any explicit duration "
                "and a concrete impact when stated, including reported numbers. If the draft label "
                "is INSUFFICIENT_INFORMATION, explain what is unclear without naming a disorder as "
                "the likely explanation. A request to stop never implies severity, cause, care "
                "preferences or lack of interest in support. Base material gaps on earlier "
                "clinical content, not the stop request itself. Do not reassign the cause of an "
                "effect. If the patient explicitly said what caused an impact, preserve that link "
                "and avoid assigning it to a different symptom. Avoid adding what the patient values. Use 'how often' to express an "
                "unknown frequency. Avoid 'constant', 'constantly', 'always', 'all the time', "
                "'every single day' and 'nonstop' unless those are the patient's own words."
            )
        if role == "final_review" and sparse_summary is not None:
            system = (
                "The reviewed summary is supplied in synthesis.summary. Copy all three fields "
                "verbatim for this sparse interview. Cite the single patient turn in both source "
                "lists. Review every supplied care item and any material gaps using the detailed "
                "rules below. A gap must use a supplied topics key and an exact patient quote. "
                "Return an empty material_gaps list if no gap qualifies.\n\n" + system
            )
        if role == "care_context" and cfg.get("strict_fast_final"):
            system += (
                '\nMost fields may have no evidence. Begin with {"items":[],"concern_ids":[],'
                '"function_ids":[],"next_step":null} and add only directly supported entries. '
                'A symptom or missed work by itself does not establish any care field. '
                'A bare request to stop the interview is not a care preference or a next-step choice. '
                'Copy each quote exactly from its own patient message and verify that message ID. '
                'Pick a relevant existing finding ID for the clinical presenting concern, and an '
                'existing finding ID for any stated work or daily-function effect. These IDs can '
                'be present even if items is empty. Do not claim that the patient values an '
                'activity unless they said so. An account of losing interest is a symptom. '
                'Only use goals when the quote explicitly describes a desired change.'
            )
        if role == "planner" and cfg.get("combined_question") and not mock:
            system += (
                "\nIn addition to your usual fields, for ask you may return a wording object "
                "with acknowledgment and question strings. Acknowledge a difficult or personal reply "
                "in one brief, specific sentence. A short factual reply can go straight to the question. Use corrections as stated. Check prior answers for the same meaning. If the person already answered, acknowledge the oversight and ask about a distinct missing detail. "
                "Use everyday words and ask one natural, answerable question "
                "of at most 25 words with one question mark, in the language of the reply. "
                "Leave the acknowledgment empty after short or factual answers. Do not begin with 'It sounds' or 'It seems', and do not "
                "add feelings the person did not say. "
                "When the person shares a meaningful difficulty, acknowledge one concrete detail before shifting topics. Keep the acknowledgment brief and omit it when the question itself naturally shows that you listened or the answer was routine. Do not infer loss, cause, severity, or an emotion. Treat a correction as replacing the earlier fact. If a newly disclosed fact could materially change the assessment, clarify one missing aspect of it before moving to a routine topic, within the allowed planner targets. Distinguish onset, duration, frequency and daily impact. Ask only for the aspect that is missing and avoid broad restarts like asking about overall mood after it was already described. If a prior episode is mentioned, clarify the specific change they reported without labeling it. Use recent wording as a check against recycling question openings. Follow the existing participation and safety routing. "
                "If wording is uncertain, omit it. Never include wording for finish."
            )
        if cfg.get("responsive_followups") and role in ("opening_followup", "planner", "conversation"):
            system += (
                "\nUse everyday language and ask one focused, answerable question. Turns come in different shapes. Choose the one "
                "that fits this turn. After a factual reply, ask directly. After a meaningful disclosure "
                "or a difficult topic change, briefly acknowledge one grounded detail when that helps. "
                "A question that naturally picks up the detail can also be enough. "
                "When someone says they miss a person, acknowledge what they shared without assuming death, "
                "permanent separation, or ownership of a place mentioned. When they disclose a new difficulty "
                "with daily tasks, prefer a follow-up about that difficulty before changing topics. "
                "Compare the question's meaning with the history and never ask about something already answered. Ask only about a distinct unresolved detail. "
                "When revisiting a topic to clarify a material ambiguity, make the specific distinction clear. "
                "If the person says they already told you something, acknowledge the specific oversight, use their "
                "earlier answer, and move to an unresolved detail. Use corrected facts. "
                "If the person says the interview is too much, keep the question simple and respect their "
                "participation choices under the existing workflow. "
                "If an earlier similar period is relevant, ask about a distinct missing detail only. Never repeat a question or topic that was already asked earlier in the conversation. Do not parrot the person back. Avoid repeating recent acknowledgment patterns. Never begin with these hollow openers "
                "such as 'It sounds', 'That sounds', 'It seems', 'It makes sense', 'I hear you', or "
                "'Thank you for sharing'. Respect reported detail and do not add feelings they did not say. Do not add frequencies or causal links the person "
                "did not provide. Do not endorse harsh self-judgments."
                " When the person shares a meaningful difficulty, acknowledge one concrete detail before shifting topics. Keep the acknowledgment brief and omit it when the question itself naturally shows that you listened or the answer was routine. Do not infer loss, cause, severity, or an emotion. Treat a correction as replacing the earlier fact. If a newly disclosed fact could materially change the assessment, clarify one missing aspect of it before moving to a routine topic, within the allowed planner targets. Distinguish onset, duration, frequency and daily impact. Ask only for the aspect that is missing and avoid broad restarts like asking about overall mood after it was already described. If a prior episode is mentioned, clarify the specific change they reported without labeling it. Use recent wording as a check against recycling question openings. Follow the existing participation and safety routing."
            )
        payload = {**payload, "scope": scope}
        log.write("agent_input", role=role, input=payload)
        if role == "conversation":
            target_id = payload["target"]["target_id"]
            returned = folder / ("returned_" + target_id + ".json")
            if returned.exists():
                return load_json(returned)

        def validator(obj):
            check(obj)
            return []

        def measured(active):
            started = perf_counter()
            outcome = "exception"
            category = None
            status_code = None
            deadline_token = interactive_deadline.set(turn_deadline) if guarded and turn_deadline is not None else None
            http = [] if active.cfg["provider"] == "gemini" else None
            timing_token = gemini_http_timing.set(http)
            try:
                remaining_interactive_time()
                result, details = active.call_json(role, system, payload, validator, context=payload)
                remaining_interactive_time()
                outcome = "accepted" if result is not None else "validation_failed"
                return result, details
            except ProviderError as error:
                outcome = "provider_error"
                message = str(error).lower()
                match = re.match(r"http (\d{3}):", message)
                if match:
                    status_code = int(match[1])
                    category = "http_rejected"
                elif isinstance(error, QuotaExhausted):
                    status_code = 429
                    category = "rate_or_quota"
                elif "timed out" in message or "timeout" in message:
                    category = "timeout"
                elif message.startswith("network error"):
                    category = "network"
                elif "too large" in message or "request needs about" in message:
                    category = "request_size"
                else:
                    category = "unclassified_provider_error"
                if guarded and category == "timeout" and not isinstance(error, InteractiveDeadlineExceeded):
                    raise InteractiveDeadlineExceeded("Gemini request timed out.") from error
                raise
            finally:
                if deadline_token is not None:
                    interactive_deadline.reset(deadline_token)
                gemini_http_timing.reset(timing_token)
                finished = perf_counter()
                total_ms = (finished - started) * 1000
                timing = {} if http is None else {
                    "gemini_http": http,
                    "outside_http_ms": round(max(0, total_ms - sum(row["request_ms"] for row in http)), 1),
                }
                active.log.write("stage_timing", role=role, model=active.cfg["model_id"],
                          outcome=outcome, category=category, http_status=status_code,
                          start_monotonic_ms=round(started * 1000, 3),
                          end_monotonic_ms=round(finished * 1000, 3),
                          ms=round(total_ms, 1), **timing)

        active_caller = alternate_caller if alternate_caller is not None else caller
        routed = None
        if fast_caller is not None and role in ("extractor", "planner", "conversation", "opening_followup"):
            routed = fast_caller
        elif role in cfg.get("fast_final_roles", ()) and not mock:
            final_model = cfg["fast_final_model"]
            routed = LLMCaller(build_client(cfg, final_model, mock), final_model,
                               active_caller.log, active_caller.cache,
                               {**params, "max_tokens": final_model["max_tokens"]},
                               max_repairs=int(cfg.get("strict_fast_final", False)))
        if routed is not None:
            route = {"role": role, "system": system, "payload": payload}
            if routed is not fast_caller:
                route["model"] = routed.cfg["model_id"]
            route_key = sha256_obj(route)
            fallback_marker = folder / f"ff_{route_key[:16]}.json"
            if guarded or not fallback_marker.exists():
                try:
                    result, details = measured(routed)
                except ProviderError as error:
                    if guarded:
                        raise
                    reason = type(error).__name__
                else:
                    if result is not None:
                        if routed is not fast_caller:
                            active_caller.usage.update(routed.usage)
                            active_caller.models_returned.update(routed.models_returned)
                        return result
                    reason = "validation"
                if guarded:
                    routed.log.write("interactive_validation_exhausted", role=role)
                    if role == "opening_followup":
                        return None
                    raise InteractiveDeadlineExceeded(
                        f"Fast {role} did not produce a validated result within the interactive budget."
                    )
                dump_json(fallback_marker, {"reason": reason})
                routed.log.write("fast_fallback", role=role, reason=reason)
        if role == "opening_followup":
            return None
        result, details = measured(active_caller)
        if result is None:
            if role == "conversation":
                log.write("wording_returned", target_id=target_id, errors=details["errors"])
                result = {"status":"return_to_planner", "acknowledgment":"", "question":"", "target_id":target_id}
                dump_json(returned, result)
                return result
            raise ValueError(f"{role} returned an invalid output: {details['errors']}")
        return result

    def extract(reply, pending_topic):
        nonlocal unrelated_streak, proposed_plan
        def check(obj):
            fields(obj, "updates coverage_updates reply_route stop_quote")
            require(obj["reply_route"] in ("engaged", "unrelated", "unclear_choice"), "Invalid reply route.")
            if obj["reply_route"] != "engaged":
                require(obj["updates"] == [] and obj["coverage_updates"] == [] and obj["stop_quote"] is None,
                        "An unrelated reply or unclear choice must not change evidence or coverage.")
            if obj["reply_route"] == "unclear_choice":
                require(history[-2]["kind"] == "direction_check", "Unclear choice applies only to the direction check.")
            require(isinstance(obj["updates"], list), "Updates must be an array.")
            earlier = {m["message_id"] for m in history[:-1]}
            known = {f["finding_id"] for f in evidence}
            for u in obj["updates"]:
                fields(u, "topic status time_reference attributes quote message_id context_message_ids related_finding_id")
                require(nonempty(u["topic"]), "Finding topic is empty.")
                require(u["status"] in ("reported_present", "reported_absent", "unclear"), "Unknown finding status.")
                require(u["time_reference"] is None or nonempty(u["time_reference"]), "Invalid time reference.")
                require(isinstance(u["attributes"], dict), "Attributes must be an object.")
                require(nonempty(u["quote"]) and u["quote"] in reply["text"], "Quote must occur verbatim in the reply.")
                require(u["message_id"] == reply["message_id"], "Use the current patient message ID.")
                require(ids_valid(u["context_message_ids"], earlier), "Context must refer to earlier messages.")
                require(u["related_finding_id"] is None or u["related_finding_id"] in known, "Unknown related finding ID.")
            require(isinstance(obj["coverage_updates"], list), "Coverage updates must be an array.")
            seen = set()
            for entry in obj["coverage_updates"]:
                fields(entry, "topic status quote")
                require(isinstance(entry["topic"], str) and entry["topic"] in TOPICS
                        and entry["topic"] not in seen, "Use distinct supplied topic IDs.")
                seen.add(entry["topic"])
                require(entry["status"] in REPORTED, "Unknown coverage status.")
                require(nonempty(entry["quote"]) and entry["quote"] in reply["text"], "Use a verbatim patient quote.")
            require(obj["stop_quote"] is None or (nonempty(obj["stop_quote"])
                    and obj["stop_quote"] in reply["text"]), "Use a verbatim stop request or null.")

        normalized = reply["text"].strip().replace("’", "'")
        action = participation_action(reply["text"])
        limit = None
        if pending_topic:
            if action == "skip" or BARE_DECLINE.fullmatch(normalized):
                limit = "declined"
            elif BARE_UNKNOWN.fullmatch(normalized):
                limit = "unknown"
        if action == "stop" or (cfg.get("local_bare_stop") and BARE_STOP.fullmatch(normalized)):
            updates = {"updates": [], "coverage_updates": [], "reply_route": "engaged",
                       "stop_quote": reply["text"]}
            check(updates)
            log.write("local_stop_extraction", role="extractor", message_id=reply["message_id"])
        elif action == "skip" or limit:
            coverage_updates = [{"topic": pending_topic, "status": limit, "quote": reply["text"]}] if limit else []
            updates = {"updates": [], "coverage_updates": coverage_updates,
                       "reply_route": "engaged", "stop_quote": None}
            log.write("participation_limit", message_id=reply["message_id"], topic=pending_topic, status=limit)
        else:
            payload = {"history": history, "evidence": evidence,
                       "latest_patient_message_id": reply["message_id"], "pending_topic": pending_topic,
                       "topics": TOPICS, "coverage": coverage, "knowledge": cfg["knowledge"]}
            updates = None
            if cfg.get("single_opening_followup") and fast_caller is not None and len(history) == 2:
                def check_combined(obj):
                    fields(obj, "extraction plan")
                    check(obj["extraction"])

                combined = call("opening_followup", {**payload, "eligible_topics": eligible_topics(
                    coverage, asked, 1)}, check_combined)
                if combined is not None:
                    updates = combined["extraction"]
                    proposed_plan = combined["plan"]
            if updates is None:
                updates = call("extractor", payload, check)
        for update in updates["updates"]:
            evidence.append({**update, "finding_id": f"f{len(evidence)+1:04}"})
        for entry in updates["coverage_updates"]:
            topic = entry["topic"]
            previous_status = coverage.get(topic, {}).get("status")
            if previous_status == "declined" or (previous_status in TERMINAL and entry["status"] == "partial"):
                continue
            coverage[topic] = {**entry, "message_id": reply["message_id"]}
        unrelated_streak = unrelated_streak + 1 if updates["reply_route"] != "engaged" else 0
        log.write("reply_route", message_id=reply["message_id"], pending_topic=pending_topic,
                  route=updates["reply_route"], unrelated_streak=unrelated_streak)
        if len(history) >= len(prior):
            dump_json(folder / "evidence.json", evidence)
            dump_json(folder / "coverage.json", {t: coverage.get(t, {"status": "unresolved"}) for t in TOPICS})
        return updates["stop_quote"] is not None or bool(BARE_STOP.fullmatch(normalized))

    def respond(pending_topic=None):
        question_id = history[-1]["message_id"]
        if question_id not in replies:
            raise AwaitingReply()
        # A regenerated target may belong to different wording. Extract from the actual
        # question and answer without using the regenerated target as a coverage shortcut.
        if question_id in restored_wording:
            pending_topic = None
        return extract(add("patient", replies[question_id], "answer"), pending_topic)

    def known_findings(ids):
        return ids_valid(ids, {f["finding_id"] for f in evidence})

    def plan_check(obj):
        if cfg.get("combined_question") and not mock and isinstance(obj, dict):
            obj = {key: value for key, value in obj.items() if key != "wording"}
        fields(obj, "action topic information_goal listening_quote reason evidence_ids")
        quote = obj["listening_quote"]
        require(quote is None or (obj["action"] == "ask" and nonempty(quote) and quote in history[-1]["text"]),
                "Use null or copy a short exact phrase from the latest patient reply. Use null for finish.")
        require(nonempty(obj["reason"]) and known_findings(obj["evidence_ids"]), "Invalid reason or evidence IDs.")
        if obj["action"] == "ask":
            require(nonempty(obj["topic"]) and nonempty(obj["information_goal"]), "A question needs a topic and goal.")
            require(obj["topic"] in eligible, "Select an eligible topic. Answered, unknown, declined and deferred topics are blocked.")
            require(not EXCLUDED_TOPICS.search(obj["topic"] + " " + obj["information_goal"]), "Choose an in-scope topic.")
        else:
            require(participation_action(history[-1]["text"]) != "skip", "Continue on a different eligible topic after a skip.")
            require(obj["action"] == "finish" and obj["topic"] is None and obj["information_goal"] is None,
                    "Finish requires null topic and goal.")
            require(obj["evidence_ids"] or not evidence, "Identify the finding(s) relevant to your finish decision.")

    def speak(target):
        def check(obj):
            validate_follow_up(obj, target["target_id"], history, target["listening_quote"],
                               optional_acknowledgment=cfg.get("optional_acknowledgment_fallback", False))

        return call("conversation", {"stage": "follow_up", "history": history, "target": target,
                    "evidence": evidence, "coverage": coverage,
                    "knowledge": cfg["knowledge"]}, check)

    def synthesis_check(obj):
        fields(obj, "summary provisional_label rationale supporting_finding_ids alternatives missing_information")
        summary = patient_summary(obj["summary"])
        require(obj["provisional_label"] in label_ids, "Invalid provisional label.")
        require(not bare_stop_only or obj["provisional_label"] == "INSUFFICIENT_INFORMATION",
                "Use INSUFFICIENT_INFORMATION for this explicitly stopped interview with sparse evidence.")
        require("?" not in summary,
                "End the provisional summary with a statement, without a question.")
        require(not re.search(r"\bone (?:possible explanation|possibility) is\b", summary, re.I),
                "Connect the tentative interpretation directly to what the person described.")
        require(not re.search(r"\byou (?:definitely have|are diagnosed with|meet (?:all )?(?:the )?(?:diagnostic )?criteria for)\b|\byour diagnosis is\b", summary, re.I),
                "Describe a working impression in patient-facing language without confirming a diagnosis.")
        require(nonempty(obj["rationale"]), "Explain the provisional conclusion and key uncertainty.")
        require(not EXCLUDED_TOPICS.search(summary), "Keep the patient-facing summary within the study scope.")
        require(known_findings(obj["supporting_finding_ids"]), "Unknown supporting evidence ID.")
        require(obj["provisional_label"] == "INSUFFICIENT_INFORMATION" or obj["supporting_finding_ids"],
                "A definite label needs cited evidence.")
        require(isinstance(obj["alternatives"], list), "Alternatives must be an array.")
        for alternative in obj["alternatives"]:
            fields(alternative, "label reason finding_ids")
            require(alternative["label"] in label_ids and nonempty(alternative["reason"])
                    and known_findings(alternative["finding_ids"]), "Invalid alternative.")
        require(isinstance(obj["missing_information"], list)
                and all(nonempty(x) for x in obj["missing_information"]), "Invalid missing-information list.")

    try:
        add("interviewer", opening_message(cfg["opening"], name), "opening")
        stop = respond()
        followups = 0
        end_reason = "question_budget"
        for attempt in range(cfg["max_followups"] + 3):
            if stop:
                end_reason = "patient_stop"
                break
            if followups >= cfg["max_followups"]:
                break
            if unrelated_streak >= 2:
                add("interviewer", "We can leave that there. Would you like to talk about something else that’s been affecting you, or pause here?", "direction_check")
                followups += 1
                stop = respond()
                if not stop and unrelated_streak:
                    end_reason = "no_interview_direction"
                    break
                continue
            eligible = eligible_topics(coverage, asked, followups + 1)
            if not eligible:
                end_reason = "no_eligible_topics"
                break
            priority = ("presenting_pattern" if "presenting_pattern" in eligible
                        and coverage["presenting_pattern"]["status"] == "partial"
                        and not any(goal["topic"] == "presenting_pattern" for goal in asked) else None)
            plan, proposed_plan = proposed_plan, None
            if plan is not None:
                try:
                    plan_check(plan)
                    require(plan["action"] == "ask", "The opening follow-up must ask a question.")
                    fields(plan.get("wording"), "acknowledgment question")
                    target_id = f"q{attempt+1:03}"
                    proposal = {**plan["wording"], "status": "send", "target_id": target_id}
                    validate_follow_up(proposal, target_id, history, plan["listening_quote"],
                                       optional_acknowledgment=cfg.get("optional_acknowledgment_fallback", False))
                    plan["wording"]["acknowledgment"] = proposal["acknowledgment"]
                except (ValueError, TypeError):
                    log.write("fast_fallback", role="opening_followup", reason="plan_or_wording_validation")
                    plan = None
            elif cfg.get("single_opening_followup") and len(history) == 2 and fast_caller is not None:
                log.write("opening_plan_unavailable")
            if plan is None:
                plan = call("planner", {"history": history, "evidence": evidence, "asked_targets": asked,
                            "topics": TOPICS, "coverage": coverage, "eligible_topics": eligible,
                            "priority_topic": priority,
                            "partly_answered_topics": [t for t in eligible if coverage.get(t, {}).get("status") == "partial"],
                            "remaining_turns": cfg["max_followups"] - followups,
                            "knowledge": cfg["knowledge"]}, plan_check)
            wording = plan.pop("wording", None) if cfg.get("combined_question") and not mock else None
            decisions.append({"after_turn":history[-1]["message_id"], **plan})
            dump_json(folder / "planner_decisions.json", decisions)
            if plan["action"] == "finish":
                end_reason = "planner_finish"
                break
            target = {**plan, "target_id": f"q{attempt+1:03}"}
            message = None
            if isinstance(wording, dict) and set(wording) == {"acknowledgment", "question"}:
                proposal = {**wording, "status": "send", "target_id": target["target_id"]}
                try:
                    validate_follow_up(proposal, target["target_id"], history, target["listening_quote"],
                                       optional_acknowledgment=cfg.get("optional_acknowledgment_fallback", False))
                except (ValueError, TypeError):
                    log.write("combined_wording", accepted=False, target_id=target["target_id"])
                else:
                    message = proposal
                    log.write("combined_wording", accepted=True, target_id=target["target_id"])
            if message is None:
                message = speak(target)
            asked.append({**target, "status": "sent" if message["status"] == "send" else "returned",
                          "answer_count": followups + 1})
            decisions[-1]["delivery"] = message["status"]
            dump_json(folder / "planner_decisions.json", decisions)
            if message["status"] == "return_to_planner":
                end_reason = "planner_attempt_budget"
                continue
            followups += 1
            spoken = spoken_follow_up(message, history)
            if participation_action(history[-1]["text"]) == "skip":
                spoken = "We can skip that topic. " + message["question"].strip()
            question = add("interviewer", spoken, "follow_up")
            if question["message_id"] in restored_wording:
                asked.pop()
                decisions[-1]["delivery"] = "restored_displayed_question"
                dump_json(folder / "planner_decisions.json", decisions)
            stop = respond(target["topic"])
        else:
            end_reason = "planner_attempt_budget"
        if stop:
            end_reason = "patient_stop"
        elif end_reason != "no_interview_direction" and followups == cfg["max_followups"]:
            end_reason = "question_budget"
        patient_turns = [turn for turn in history if turn["speaker"] == "patient"]
        if on_finalizing is not None:
            on_finalizing(patient_turns, end_reason)
        if end_reason == "patient_stop" and not evidence:
            closing = "Of course. We can stop here."
            synthesis = {"summary": closing, "provisional_label": "INSUFFICIENT_INFORMATION",
                         "supporting_finding_ids": [], "alternatives": [],
                         "rationale": "The interview ended without enough information for an assessment.",
                         "summary_source_turns": {"experience": [], "meaning": []},
                         "missing_information": [], "reviewed_gaps": []}
            labels = {entry["label_id"]: entry["name"] for entry in cfg["allowed_labels"]}
            source = {"protocol": PROTOCOL, "case_id": status["case"], "run_id": folder.name,
                      "interview_finished_at": datetime.now(timezone.utc).isoformat(), "stop_reason": end_reason}
            handoff = build_handoff(source, empty_notes(), history, evidence, synthesis, labels)
            add("interviewer", closing, "closing")
            dump_json(folder / "evidence.json", evidence)
            dump_json(folder / "synthesis.json", synthesis)
            dump_json(folder / "assessment_handoff.json", handoff)
            dump_json(folder / "planner_decisions.json", decisions)
            status.update(state="complete", end_reason=end_reason, followups=followups,
                          planner_chose_to_finish=False, remaining_assessment_gaps=[])
            return status
        generic_topics = {"main_concern", "presenting_pattern", "timing", "daily_impact"}
        documented_topics = {topic for topic, entry in coverage.items()
                             if entry["status"] in ("answered", "partial")} - generic_topics
        sparse_topics = {"mood", "interest", "sleep", "energy", "appetite",
                         "concentration", "self_view", "movement"}
        bare_stop_only = (
            cfg.get("grounded_fast_final", False) and end_reason == "patient_stop"
            and len(patient_turns) == 2 and len(patient_turns[0]["text"].split()) <= 30
            and BARE_STOP.fullmatch(patient_turns[-1]["text"].strip().replace("’", "'"))
            and len(documented_topics) <= 2 and documented_topics <= sparse_topics
        )
        if cfg.get("restore_quoted_durations"):
            for finding in evidence:
                reference = finding["time_reference"]
                if reference and EXPLICIT_DURATION.search(f"for {reference}"):
                    if reference.casefold() not in finding["quote"].casefold():
                        finding["time_reference"] = None
                        log.write("unquoted_duration_removed", role="extractor",
                                  finding_id=finding["finding_id"], time_reference=reference)
                if (finding["time_reference"] is None
                        and finding["topic"] not in {"daily_impact", "work_impact", "functional_impact"}):
                    durations = EXPLICIT_DURATION.findall(finding["quote"])
                    if len(durations) == 1:
                        finding["time_reference"] = durations[0]
                        log.write("restored_quoted_duration", role="extractor",
                                  finding_id=finding["finding_id"], time_reference=durations[0])
            dump_json(folder / "evidence.json", evidence)
        synthesis_inputs = {"history": history, "evidence": evidence, "end_reason": end_reason,
                            "coverage": {t: coverage.get(t, {"status": "unresolved"}) for t in TOPICS},
                            "allowed_labels": cfg["allowed_labels"], "knowledge": cfg["knowledge"]}
        if cfg.get("compact_synthesis"):
            # Keep source text, identifiers and meaningful finding metadata.
            # Missing optional finding fields represent null or empty values.
            synthesis_inputs["history"] = [
                {key: turn[key] for key in ("message_id", "speaker", "text")} for turn in history
            ]
            synthesis_inputs["evidence"] = [
                {key: value for key, value in finding.items() if value not in (None, [], {})}
                for finding in evidence
            ]
            synthesis_inputs["coverage"] = coverage
        clinical_history = history
        if bare_stop_only:
            # Keep the procedural stop in the transcript and stop reason, and keep
            # every substantive source turn available to all three final roles.
            clinical_history = history[:-1]
            synthesis_inputs["history"] = [
                turn for turn in synthesis_inputs["history"]
                if turn["message_id"] != patient_turns[-1]["message_id"]
            ]
            opening_reply = patient_turns[0]
            sparse_summary = {
                "experience": f'You said, “{opening_reply["text"]}”',
                "meaning": "We did not get to explore how this has varied or whether anything else has changed.",
                "impression": "There is too little information from this conversation to tell what is behind these changes.",
            }
        care_inputs = {"history": clinical_history, "evidence": evidence, "care_fields": CARE_FIELDS,
                       "assessment_end_reason": end_reason, "knowledge": None}

        def validate_care(obj):
            checked_context(obj, history, evidence)
            if not cfg.get("grounded_fast_final"):
                return
            choices = [*obj["items"], obj["next_step"]]
            require(not any(row and BARE_STOP.fullmatch(row["quote"].strip().replace("’", "'"))
                            for row in choices),
                    "An exact request to stop the interview supplies no care item or next-step choice.")

        def generate_care():
            # The parallel worker owns its cache and provider client. Keep its
            # event output separate so concurrent requests never interleave writes.
            worker_log = EventLog(folder / f"events_care_{uuid4().hex}.jsonl")
            worker_cache = ResponseCache(folder / "care_responses.jsonl")
            try:
                worker_client = build_client(cfg, model, mock)
                worker = LLMCaller(worker_client, model, worker_log, worker_cache, params)
                result = call("care_context", care_inputs, validate_care,
                              alternate_caller=worker)
                return result, worker
            finally:
                worker_cache.close()
                worker_log.close()

        if cfg.get("parallel_final"):
            from concurrent.futures import ThreadPoolExecutor

            with ThreadPoolExecutor(max_workers=1) as pool:
                care_job = pool.submit(generate_care)
                synthesis = call("synthesis", synthesis_inputs, synthesis_check)
                notes, worker = care_job.result()
            caller.usage.update(worker.usage)
            caller.models_returned.update(worker.models_returned)
        else:
            synthesis = call("synthesis", synthesis_inputs, synthesis_check)
        gaps = in_scope_gaps(synthesis["missing_information"], coverage)
        if len(gaps) != len(synthesis["missing_information"]):
            log.write("scope_filter", omitted_missing_information=len(synthesis["missing_information"])-len(gaps))
        synthesis = {**synthesis, "missing_information":gaps}
        label_names = {entry["label_id"]: entry["name"] for entry in cfg["allowed_labels"]}
        if not cfg.get("parallel_final"):
            notes = call("care_context", care_inputs, validate_care)
        if cfg.get("grounded_fast_final"):
            for output, topics in (
                ("concern_ids", {"main_concern", "presenting_concern", "mood", "interest", "sleep"}),
                ("function_ids", {"daily_impact", "work_impact", "functional_impact"}),
            ):
                if not notes[output]:
                    notes[output] = [finding["finding_id"] for finding in evidence
                                     if finding["topic"] in topics
                                     and finding["status"] == "reported_present"]
                if not notes[output]:
                    # Extractors may use free-text finding topics. The separately
                    # validated coverage entry can still identify the exact quote.
                    for topic in sorted(topics - {"main_concern"}):
                        entry = coverage.get(topic, {})
                        if entry.get("status") not in ("answered", "partial"):
                            continue
                        notes[output].extend(
                            finding["finding_id"] for finding in evidence
                            if finding["status"] == "reported_present"
                            and finding["message_id"] == entry["message_id"]
                            and finding["quote"] == entry["quote"]
                        )
                    notes[output] = list(dict.fromkeys(notes[output]))

        if sparse_summary is not None:
            anchored = {**synthesis, "summary": {**synthesis["summary"], **sparse_summary}}
            try:
                synthesis_check(anchored)
            except ValueError:
                # An arbitrary opening quote can contain questions or out-of-scope
                # wording. In that case the review works from its ordinary draft.
                sparse_summary = None
            else:
                synthesis = anchored

        unsupported_care = []
        if bare_stop_only:
            # An opening about symptoms is not a question about care. Keep
            # model-proposed items in order for review and require direct wording
            # before accepting these especially easy-to-confuse fields.
            care_cues = {
                "goals": r"\b(?:want|wish|hope|would like|goal|aim|trying|need)\b|\bi['’]d like\b",
                "reason_for_seeking_help": r"\b(?:came|here|seek\w*|help|visit|appointment|reach\w*|consult\w*)\b",
                "coping_strategies": r"\b(?:cope|coping|helps?|manage|when|whenever|calm|distract\w*|trying|try)\b",
            }
            unsupported_care = [index for index, item in enumerate(notes["items"])
                                if item["field"] in care_cues and item["status"] == "reported"
                                and not re.search(care_cues[item["field"]], item["quote"], re.I)]

        def review_check(obj):
            if sparse_summary is not None:
                fields(obj, "summary source_turns omit_item_indices material_gaps")
                patient_summary(obj["summary"])
                obj["summary"].update(sparse_summary)
            check_final_review(obj, clinical_history, notes["items"], gaps, coverage)
            if unsupported_care:
                obj["omit_item_indices"] = sorted(set(obj["omit_item_indices"]) | set(unsupported_care))
                log.write("unsupported_care_omitted", role="final_review", indices=unsupported_care)
            synthesis_check({**synthesis, "summary":obj["summary"]})
            for field, ids in obj["source_turns"].items():
                check_reflection(obj["summary"][field], [t["text"] for t in history if t["message_id"] in ids])
            check_impression(obj["summary"]["impression"])
            if cfg.get("grounded_fast_final") and synthesis["provisional_label"] == "INSUFFICIENT_INFORMATION":
                require(not re.search(
                    r"\b(?:depress(?:ion|ive)|dysthymia|adjustment disorder|sleep disorder)\b",
                    obj["summary"]["impression"], re.I),
                    "Insufficient information: describe what is unresolved without suggesting a diagnosis.")
            closing_text = patient_summary(obj["summary"]).replace("’", "'")
            require(not re.search(r"\byou (?:do not|don't|cannot|can't) have (?:depression|(?:a |any )?(?:depressive|mental) disorder)\b|\b(?:we can|this|that) rules? out depression\b", closing_text, re.I),
                    "Describe the observed pattern and keep any conclusion about absence provisional.")

        review = call("final_review", {"history":clinical_history, "synthesis":synthesis, "items":notes["items"],
                      "end_reason":end_reason, "topics":TOPICS, "coverage":coverage, "knowledge":None}, review_check)
        notes = {**notes, "items":[row for i,row in enumerate(notes["items"]) if i not in review["omit_item_indices"]]}
        gap_review = [{"gap":gaps[row["index"]], **row} for row in review["material_gaps"]]
        synthesis = {**synthesis, "summary":patient_summary(review["summary"]), "summary_source_turns":review["source_turns"],
                     "missing_information":[row["gap"] for row in gap_review], "reviewed_gaps":gap_review}
        dump_json(folder / "synthesis.json", synthesis)
        if end_reason == "patient_stop":
            closing = "Of course. We can stop here."
        elif end_reason == "no_interview_direction":
            closing = "We can leave it here for today. Thank you for taking the time to talk."
        else:
            closing = synthesis["summary"]
        add("interviewer", closing, "closing")
        source = {"protocol":PROTOCOL, "case_id":status["case"], "run_id":folder.name,
                  "interview_finished_at":datetime.now(timezone.utc).isoformat(), "stop_reason":end_reason}
        dump_json(folder / "assessment_handoff.json", build_handoff(source, notes, history, evidence, synthesis, label_names))
        dump_json(folder / "planner_decisions.json", decisions)
        status.update(state="complete", end_reason=end_reason, followups=followups,
                      planner_chose_to_finish=(end_reason == "planner_finish"),
                      remaining_assessment_gaps=synthesis["missing_information"])
    except AwaitingReply:
        status.update(state="awaiting_reply")
    except InteractiveDeadlineExceeded as error:
        status.update(state="interactive_timeout", error=str(error))
    except QuotaExhausted as error:
        status.update(state="quota_limited", error=str(error))
    except KeyboardInterrupt:
        status.update(state="interrupted")
        raise
    except (ValueError, ProviderError, OSError) as error:
        status.update(state="failed", error=f"{type(error).__name__}: {error}")
    finally:
        status["finished"] = datetime.now(timezone.utc).isoformat()
        status["models_returned"] = {"assessment": sorted(caller.models_returned)}
        status["usage"] = {"assessment": caller.usage}
        if fast_caller is not None:
            status["usage"]["fast_interviewer"] = fast_caller.usage
            status["models_returned"]["fast_interviewer"] = sorted(fast_caller.models_returned)
        dump_json(folder / "status.json", status)
        log.write("interview_end", **status)
        log.close()
        cache.close()
    return status
