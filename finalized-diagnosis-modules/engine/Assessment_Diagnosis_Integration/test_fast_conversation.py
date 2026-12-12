from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from jsonschema import Draft202012Validator

from assessment_component.evaluate import evaluate
from assessment_component.gemini_profile import GeminiAssessmentService, response_schema
from assessment_component.run import LLMCaller
from pathlib import Path


class FastConversationTests(TestCase):
    def test_opening_acknowledgment_and_topic_request_use_one_model_call(self):
        for acknowledgment, expected in [
            ("Getting through those shifts sounds tiring.",
             "Getting through those shifts sounds tiring. What has been hardest about work lately?"),
            ("You always feel tired.", "What has been hardest about work lately?"),
        ]:
            with self.subTest(acknowledgment=acknowledgment), TemporaryDirectory() as folder:
                service = GeminiAssessmentService(folder, mock=True)
                service.mock = False
                roles = []

                def respond(_caller, role, system, _payload, validate, **_kwargs):
                    roles.append(role)
                    self.assertIn("follow their lead", system)
                    result = {
                        "extraction": {"updates": [], "coverage_updates": [],
                                       "reply_route": "engaged", "stop_quote": None},
                        "plan": {"action": "ask", "topic": "daily_impact",
                                 "information_goal": "How work has been affected",
                                 "listening_quote": None, "reason": "The patient chose work.",
                                 "evidence_ids": [], "wording": {"acknowledgment": acknowledgment,
                                     "question": "What has been hardest about work lately?"}},
                    }
                    validate(result)
                    return result, {}

                with patch("assessment_component.run.build_client", return_value=object()), \
                     patch.object(LLMCaller, "call_json", respond):
                    first = service.start_session(fictional_name="Alex", age=30)
                    second = service.submit_reply(first["session_id"], question_id=first["question_id"],
                                                  text="These shifts are tiring. Can we talk about work first?")
                self.assertEqual(second["text"], expected)
                self.assertEqual(roles, ["opening_followup"])

    def test_stop_at_opening_needs_no_model_call_and_keeps_handoff_valid(self):
        with TemporaryDirectory() as folder:
            service = GeminiAssessmentService(folder, mock=True)
            with patch.object(LLMCaller, "call_json", side_effect=AssertionError("Unexpected model call")):
                first = service.start_session(fictional_name="Alex", age=30)
                result = service.submit_reply(first["session_id"], question_id=first["question_id"],
                                              text="Could we stop for today?")
            self.assertEqual(result["state"], "complete")
            self.assertEqual(result["end_reason"], "patient_stop")
            self.assertIsNone(result["question_id"])
            self.assertEqual(result["text"], "Of course. We can stop here.")
            self.assertEqual(result["handoff"]["assessment"]["primary_label"], "INSUFFICIENT_INFORMATION")
            self.assertTrue(evaluate(Path(folder) / first["session_id"])["passed"])

    def test_structured_follow_up_schema_allows_an_acknowledgment(self):
        wording = {"acknowledgment": "That sounds tiring.", "question": "How long has it felt this way?"}
        planner = response_schema("planner", {"eligible_topics": ["timing"], "evidence": []})
        Draft202012Validator(planner).validate({
            "action": "ask", "topic": "timing", "information_goal": "When it started",
            "listening_quote": None, "reason": "The timeline is unclear.", "evidence_ids": [],
            "wording": wording,
        })
        conversation = response_schema("conversation", {"target": {"target_id": "q001"}})
        Draft202012Validator(conversation).validate({"status": "send", "target_id": "q001", **wording})
