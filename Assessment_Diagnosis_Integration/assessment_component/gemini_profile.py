"""The benchmarked Gemini assessment profile for the integrated CLI."""
import json
import os
from contextvars import ContextVar
from math import isfinite

from . import run as engine
from .harness.providers import GeminiNativeClient
from .service import AssessmentService

INTERVIEW_MODEL = "gemini-3.5-flash-lite"
REVIEW_MODEL = "gemini-3.5-flash-lite"
BASE = "https://generativelanguage.googleapis.com/v1beta"
PROVIDER = {"base_url": BASE, "api_key_env": "GEMINI_API_KEY", "api_style": "gemini_native"}


def model_config(model, role, model_id, thinking_level):
    return {
        **model,
        "provider": "gemini",
        "model_id": model_id,
        "key": f"gemini_{role}",
        "timeout_s": 20 if role == "interviewer" else 45,
        "max_http_retries": 0,
        "rpm": None,
        "tpm": None,
        "extra": {"reasoning_effort": thinking_level},
        "fixed_gemini_thinking": True,
    }


def gemini_schema(schema):
    if isinstance(schema, list):
        return [gemini_schema(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    if "enum" in schema and "type" not in schema:
        schema = {**schema, "type": "integer" if type(schema["enum"][0]) is int else "string"}
    return {key: gemini_schema(value) for key, value in schema.items()}


def object_schema(properties):
    return {"type": "object", "properties": properties, "additionalProperties": False,
            "required": list(properties)}


def indexed_array(values, item_schema):
    return {"type": "array", "items": item_schema, "maxItems": len(values)}


def final_review_schema(context):
    text = {"type": "string", "minLength": 1}
    patient_ids = [turn["message_id"] for turn in context["history"] if turn["speaker"] == "patient"]
    citations = {"type": "array", "minItems": 1, "items": {"enum": patient_ids}}
    care_indices = list(range(len(context["items"])))
    gap_indices = list(range(len(context["synthesis"]["missing_information"])))
    gap = object_schema({
        "index": {"enum": gap_indices} if gap_indices else {"type": "integer"},
        "topic": {"enum": list(context["topics"])},
        "message_id": {"enum": patient_ids}, "quote": text, "why_it_matters": text,
    })
    return object_schema({
        "summary": object_schema(dict.fromkeys(("experience", "meaning", "impression"), text)),
        "source_turns": object_schema(dict.fromkeys(("experience", "meaning"), citations)),
        "omit_item_indices": indexed_array(
            care_indices, {"enum": care_indices} if care_indices else {"type": "integer"}
        ),
        "material_gaps": indexed_array(gap_indices, gap),
    })


def review_request(messages, context, in_scope_gaps):
    synthesis = context["synthesis"]
    gaps = in_scope_gaps(synthesis["missing_information"], context["coverage"])
    context = {**context, "synthesis": {**synthesis, "missing_information": gaps}}
    request = json.loads(messages[1]["content"])
    request["synthesis"] = context["synthesis"]
    request["gap_catalog"] = [dict(index=index, gap=gap) for index, gap in enumerate(gaps)]
    request["care_item_catalog"] = [
        dict(index=index, field=item["field"]) for index, item in enumerate(context["items"])
    ]
    instruction = (
        "Copy zero-based integer indices from the matching catalog. "
        "Use each material gap index at most once. If a catalog is empty, "
        "return an empty array for its corresponding output field."
    )
    return [
        {**messages[0], "content": messages[0]["content"] + "\n\n" + instruction},
        {**messages[1], "content": json.dumps(request, ensure_ascii=False)},
        *messages[2:],
    ], context


def choices(values):
    return {"enum": values}


def selected_ids(values):
    if not values:
        return {"type": "array", "maxItems": 0}
    return {"type": "array", "items": choices(values)}


def care_schema(context):
    # The local validator checks that each quote belongs to its cited turn.
    # Avoid enumerating the entire interview in Gemini's decoding schema.
    citation = {"message_id": {"type": "string"}, "quote": {"type": "string"}}
    item = object_schema({
        **citation,
        "field": choices(list(context["care_fields"])),
        "status": choices(["reported", "patient_unsure", "declined"]),
    })
    next_step = object_schema({
        **citation,
        "status": choices(["wants_to_discuss", "declined", "undecided"]),
    })
    finding_ids = {"type": "array", "items": {"type": "string"}}
    return object_schema({
        "items": {"type": "array", "items": item},
        "concern_ids": finding_ids,
        "function_ids": finding_ids,
        "next_step": {"anyOf": [{"type": "null"}, next_step]},
    })


def extractor_schema(context):
    text = {"type": "string", "minLength": 1}
    null = {"type": "null"}
    empty = {"type": "array", "maxItems": 0}
    history = context["history"]
    current_id = context["latest_patient_message_id"]
    known = [finding["finding_id"] for finding in context["evidence"]]
    finding = object_schema({
        "topic": text, "status": choices(["reported_present", "reported_absent", "unclear"]),
        "time_reference": {"anyOf": [text, null]}, "attributes": {"type": "object"},
        "quote": text, "message_id": choices([current_id]),
        "context_message_ids": selected_ids([turn["message_id"] for turn in history[:-1]]),
        "related_finding_id": {"anyOf": [choices(known), null]} if known else null,
    })
    coverage = object_schema({"topic": choices(list(context["topics"])),
                              "status": choices(["answered", "partial", "unknown", "declined"]),
                              "quote": text})
    alternatives = ["unrelated"]
    if len(history) >= 2 and history[-2].get("kind") == "direction_check":
        alternatives.append("unclear_choice")
    return {"anyOf": [
        object_schema({"updates": {"type": "array", "items": finding},
                       "coverage_updates": {"type": "array", "items": coverage},
                       "reply_route": choices(["engaged"]), "stop_quote": {"anyOf": [text, null]}}),
        object_schema({"updates": empty, "coverage_updates": empty,
                       "reply_route": choices(alternatives), "stop_quote": null}),
    ]}


def response_schema(role, context):
    if role == "care_context":
        return care_schema(context)
    if role == "extractor":
        return extractor_schema(context)
    if role == "final_review":
        return final_review_schema(context)
    text = {"type": "string"}
    nonempty = {"type": "string", "minLength": 1}
    empty = {"type": "string", "enum": [""]}
    null = {"type": "null"}
    wording = object_schema({"acknowledgment": text, "question": nonempty})
    if role == "planner":
        eligible = list(context["eligible_topics"])
        known = [item["finding_id"] for item in context["evidence"]]
        evidence_ids = {"type": "array", "items": {"type": "string", "enum": known}} if known else {
            "type": "array", "items": text, "maxItems": 0}
        common = {"reason": nonempty, "evidence_ids": evidence_ids}
        finish = object_schema({
            **common, "action": {"enum": ["finish"]}, "topic": null,
            "information_goal": null, "listening_quote": null,
        })
        if not eligible:
            return finish
        ask = object_schema({
            **common, "action": {"enum": ["ask"]}, "topic": {"enum": eligible},
            "information_goal": nonempty, "listening_quote": null, "wording": wording,
        })
        return {"anyOf": [ask, finish]}
    if role == "conversation":
        target_id = {"enum": [context["target"]["target_id"]]}
        return {"anyOf": [
            object_schema({"status": {"enum": ["send"]}, "target_id": target_id,
                           "acknowledgment": text, "question": nonempty}),
            object_schema({"status": {"enum": ["return_to_planner"]}, "target_id": target_id,
                           "acknowledgment": empty, "question": empty}),
        ]}
    return None


def care_messages(messages, context, bare_stop):
    if context.get("assessment_end_reason") != "patient_stop":
        return messages
    history = context.get("history", [])
    if not history:
        return messages
    last = history[-1]
    if last["speaker"] != "patient" or not bare_stop.fullmatch(
            last["text"].strip().replace("’", "'")):
        return messages
    # Retain the stop reason and source IDs. Only omit a bare procedural
    # stop from the care-context prompt; validators keep the full history.
    request = json.loads(messages[1]["content"])
    request["history"] = history[:-1]
    return [messages[0], {**messages[1], "content": json.dumps(request, ensure_ascii=False)},
            *messages[2:]]


def structured_gemini_builder(chat_client, original, bare_stop, in_scope_gaps, reviewer):
    active_format = ContextVar("gemini_response_format", default=None)

    class StructuredClient(chat_client):
        def complete_role(self, role, messages, params, context):
            if role == "care_context":
                messages = care_messages(messages, context, bare_stop)
                request = json.loads(messages[1]["content"])
                context = {**context, "history": request["history"]}
            if role == "final_review":
                messages, context = review_request(messages, context, in_scope_gaps)
            instruction = {
                "planner": "Set listening_quote to null. Put any brief, grounded response to the "
                           "patient in wording.acknowledgment and only the follow-up in wording.question.",
                "care_context": "For each citation, copy a supplied exact finding quote or the full patient turn "
                                "from its matching message ID. Omit unsupported items.",
            }.get(role)
            if instruction:
                messages = [
                    {**messages[0], "content": messages[0]["content"] + "\n\n" + instruction},
                    *messages[1:],
                ]
            schema = response_schema(role, context)
            token = active_format.set((role, schema) if schema is not None else None)
            try:
                return super().complete(messages, params)
            finally:
                active_format.reset(token)

        def _post(self, payload):
            active = active_format.get()
            if active is not None:
                role, schema = active
                payload = {**payload, "response_format": {
                    "type": "json_schema", "json_schema": {
                        "name": "sage_" + role, "strict": True, "schema": gemini_schema(schema),
                    },
                }}
            return super()._post(payload)

    def build(config, model, mock):
        if mock:
            return original(config, model, mock)
        # Service initialization precedes variant configuration. Route even
        # the initial client through Gemini using the same pinned endpoint.
        return StructuredClient(PROVIDER.copy(), model_config(model, "review", *reviewer)
                                if model.get("provider") != "gemini" else model.copy())

    return build

build_structured_client = structured_gemini_builder(
    GeminiNativeClient, engine.build_client, engine.BARE_STOP, engine.in_scope_gaps,
    (REVIEW_MODEL, "low"),
)


class GeminiAssessmentService(AssessmentService):
    def __init__(self, storage, *, mock=False):
        super().__init__(storage, mock=True)
        self.mock = mock
        configured_deadline = os.environ.get("SAGE_INTERACTIVE_DEADLINE_SECONDS")
        deadline = float(configured_deadline) if configured_deadline is not None else None
        if deadline is not None and (not isfinite(deadline) or deadline <= 0):
            raise ValueError("SAGE_INTERACTIVE_DEADLINE_SECONDS must be positive and finite.")
        interviewer = model_config(self.model, "interviewer", INTERVIEW_MODEL, "minimal")
        interviewer.update(max_tokens=1536, json_mode=True)
        final = model_config(self.model, "final", INTERVIEW_MODEL, "minimal")
        final.update(max_tokens=3072, json_mode=True)
        self.model = model_config(self.model, "review", REVIEW_MODEL, "low")
        self.model["max_tokens"] = 3072
        self.cfg.update(
            providers={"gemini": PROVIDER.copy()},
            structured_gemini=True, interactive_timeout_s=deadline,
            combined_question=True, parallel_final=True, single_opening_followup=True,
            optional_acknowledgment_fallback=True,
            grounded_fast_final=True, strict_fast_final=True, restore_quoted_durations=True,
            local_bare_stop=True, compact_synthesis=False,
            fast_interviewer=interviewer, fast_final_model=final,
            fast_final_roles=["synthesis", "care_context", "final_review"],
        )
        self.prompts["extractor"] += (
            '\nStrict output shape: each coverage_updates entry must have exactly '
            '{"topic": "<supplied ID>", "status": "<coverage status>", "quote": "<exact excerpt>"}. '
            'Do not include message_id, context, or any other key in a coverage entry.'
        )
        self.client = engine.build_client(self.cfg, self.model, mock)
