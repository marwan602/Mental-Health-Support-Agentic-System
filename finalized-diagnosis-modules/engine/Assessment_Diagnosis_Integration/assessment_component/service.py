"""Persisted turn-level API. A session ID is an identifier, not an access token."""
import os
import re
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from .harness.util import ROOT, dump_json, load_json
from .harness.providers import InteractiveDeadlineExceeded
from .run import EXCLUDED_TOPICS, REPLAY_MISMATCH, build_client, interview


class AssessmentReplayMismatch(RuntimeError):
    """The saved dialogue cannot be replayed consistently."""


class AssessmentProviderUnavailable(RuntimeError):
    """A temporary provider failure left the saved session ready to retry."""


@contextmanager
def session_lock(folder):
    with (folder / ".lock").open("a+b") as handle:
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise RuntimeError("This session is busy. Retry the same request.") from error
        yield


class AssessmentService:
    def __init__(self, storage, *, mock=False):
        self.storage = Path(storage).resolve()
        self.mock = mock
        self.cfg = load_json(ROOT / "config.json")
        self.model = self.cfg["interviewers"]["nemotron_ultra"]
        self.client = build_client(self.cfg, self.model, mock)
        roles = ("extractor","planner","conversation","synthesis","care_context","final_review")
        self.prompts = {r:(ROOT/"prompts"/(r+".txt")).read_text(encoding="utf8") for r in roles}

    def _folder(self, session_id):
        if not isinstance(session_id, str) or not re.fullmatch(r"[0-9a-f]{32}", session_id):
            raise ValueError("Invalid session ID.")
        folder = self.storage / session_id
        if not (folder/"inputs.json").is_file():
            raise KeyError("Unknown session.")
        return folder

    def start_session(self, *, fictional_name, age):
        if type(age) is not int or age < 18 or not isinstance(fictional_name, str) or not fictional_name.strip():
            raise ValueError("Supply a fictional adult's name and age in whole years (18 or older).")
        folder = self.storage / uuid4().hex
        folder.mkdir(parents=True)
        with session_lock(folder):
            data = {"name":fictional_name.strip(),"age":age,"mock":self.mock,"replies":{}}
            if self.cfg.get("optional_acknowledgment_fallback"):
                data["responsive_followups"] = True
            dump_json(folder/"inputs.json", data)
            return self._advance(folder, data)

    def get_session(self, session_id):
        folder = self._folder(session_id)
        with session_lock(folder):
            return self._current(folder, load_json(folder/"inputs.json"))

    def _current(self, folder, data, on_finalizing=None):
        if data["mock"] != self.mock:
            raise ValueError("Use the same live or mock mode as the original session.")
        path = folder/"current.json"
        if path.exists():
            result = load_json(path)
            if result["accepted_replies"] == len(data["replies"]):
                return result
        return self._advance(folder, data, on_finalizing)

    def submit_reply(self, session_id, *, question_id, text, on_finalizing=None):
        folder = self._folder(session_id)
        if not isinstance(text, str) or not text.strip() or not isinstance(question_id, str):
            raise ValueError("Supply the displayed question ID and a nonempty reply.")
        if EXCLUDED_TOPICS.search(text):
            raise ValueError("Input is outside this fictional study's scope.")
        text = text.strip()
        with session_lock(folder):
            data = load_json(folder/"inputs.json")
            if question_id in data["replies"]:
                if data["replies"][question_id] != text:
                    raise ValueError("A different reply was already accepted for this question.")
                return self._current(folder, data, on_finalizing)
            result = self._current(folder, data)
            if result["state"] != "awaiting_reply" or question_id != result["question_id"]:
                raise ValueError("Reply to the currently displayed question.")
            data["replies"][question_id] = text
            dump_json(folder/"inputs.json", data)
            return self._advance(folder, data, on_finalizing)

    def retry_displayed_reply(self, session_id, *, question_id, text, displayed):
        """Bind recovery to the web transcript and the same submitted engine reply."""
        folder = self._folder(session_id)
        with session_lock(folder):
            data = load_json(folder / "inputs.json")
            current = load_json(folder / "current.json")
            saved = load_json(folder / "transcript.json")
            if (data["mock"] != self.mock or current["state"] != "awaiting_reply"
                    or current["question_id"] != question_id
                    or data["replies"].get(question_id) != text
                    or current["accepted_replies"] + 1 != len(data["replies"])
                    or not displayed or displayed[-1]["message_id"] != question_id
                    or displayed[-1]["text"] != current["text"] or len(saved) < len(displayed)):
                raise AssessmentReplayMismatch(REPLAY_MISMATCH)
            committed = []
            for index, (row, prior) in enumerate(zip(displayed, saved)):
                speaker = "interviewer" if index % 2 == 0 else "patient"
                if (row["message_id"] != f"m{index + 1:04}" or row["speaker"] != speaker
                        or any(row[key] != prior.get(key) for key in ("message_id", "speaker"))):
                    raise AssessmentReplayMismatch(REPLAY_MISMATCH)
                kind = prior.get("kind")
                if speaker == "patient":
                    if kind != "answer" or row["text"] != prior.get("text") or row["text"] != data["replies"].get(displayed[index - 1]["message_id"]):
                        raise AssessmentReplayMismatch(REPLAY_MISMATCH)
                elif kind not in ({"opening"} if index == 0 else {"follow_up", "direction_check"}):
                    raise AssessmentReplayMismatch(REPLAY_MISMATCH)
                committed.append({**row, "kind": kind})

            # Keep the archived engine files. This is a separate, verified prefix for future replays.
            dump_json(folder / "displayed_prefix.json", committed)
            return self._advance(folder, data, repair=True)

    def _advance(self, folder, data, on_finalizing=None, *, repair=False):
        cfg = {**self.cfg, "responsive_followups": data.get("responsive_followups", False)}
        prefix_path = folder / "displayed_prefix.json"
        committed = load_json(prefix_path) if prefix_path.is_file() else []
        if repair:
            # Ignore any engine-only tail from an interrupted attempt until it is regenerated.
            cfg["recover_displayed_prefix"] = True
        status = interview(folder, data["name"], data["replies"], cfg, self.client, self.prompts,
                           self.model, self.mock, on_finalizing=on_finalizing, committed=committed)
        if status.get("error") == f"ValueError: {REPLAY_MISMATCH}":
            raise AssessmentReplayMismatch(REPLAY_MISMATCH)
        if status["state"] == "interactive_timeout":
            raise InteractiveDeadlineExceeded("Interactive reply deadline exceeded.")
        if status["state"] == "failed" and re.match(r"ProviderError: HTTP (?:502|503|504)\b", status.get("error", "")):
            raise AssessmentProviderUnavailable("The model provider is temporarily unavailable.")
        if status["state"] not in ("awaiting_reply","complete"):
            raise RuntimeError(f"Assessment {status['state']}. Inspect status.json and retry the same session.")
        last = load_json(folder/"transcript.json")[-1]
        complete = status["state"] == "complete"
        result = {"session_id":folder.name,"state":status["state"],"question_id":None if complete else last["message_id"],
                  "text":last["text"],"accepted_replies":len(data["replies"]),
                  "end_reason":status.get("end_reason"),
                  "handoff":load_json(folder/"assessment_handoff.json") if complete else None}
        dump_json(folder/"current.json", result)
        return result
