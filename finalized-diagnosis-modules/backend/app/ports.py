"""App-owned interfaces for the three modules. The browser API, database and UI only ever see these types;
only the adapters know the engine's classes, models, providers or files."""
from dataclasses import dataclass, field
from typing import Any, Optional, Protocol


class EngineError(Exception):
    """Stable error codes mapped from the engines' generic exceptions."""

    def __init__(self, code: str, message: str = "", retryable: bool = False):
        super().__init__(message or code)
        self.code, self.message, self.retryable = code, message or code, retryable


@dataclass
class TurnResult:
    state: str                      # awaiting_reply | complete
    text: str
    engine_question_ref: Optional[str]
    accepted_replies: int
    end_reason: Optional[str] = None   # engine value, mapped by the service
    handoff: Optional[dict] = None
    reasoning: Optional[dict] = None


class AssessmentPort(Protocol):
    mode: str
    def start(self, name: str, age: int) -> tuple[str, TurnResult]: ...      # (engine_ref, first turn)
    def reply(self, ref: str, question_ref: str, text: str) -> TurnResult: ...
    def stop(self, ref: str, question_ref: str) -> TurnResult: ...
    def get(self, ref: str) -> TurnResult: ...


@dataclass
class PlanResult:
    raw_text: str
    mode: str


class TreatmentPort(Protocol):
    mode: str
    def generate(self, record: dict) -> PlanResult: ...                      # record = unified patient_record


@dataclass
class TherapyStart:
    ref: str
    greeting: str
    agenda: dict                    # {"goal": str, "objectives": [{"phase","title","task","intervention"}]}
    reasoning: Optional[dict] = None


@dataclass
class TherapyTurn:
    state: str                      # awaiting_reply | complete
    text: str
    phase: str                      # check_in | agenda | practice | wrap_up
    session_control: str
    intervention: str = "NONE"
    safety_triggered: bool = False
    reasoning: Optional[dict] = None


@dataclass
class TherapyFinish:
    therapy_state: dict
    state_patch: dict
    archive: dict
    homework: list[str] = field(default_factory=list)
    next_topics: list[str] = field(default_factory=list)
    delivered: list[str] = field(default_factory=list)
    goal: str = ""


class TherapyPort(Protocol):
    mode: str
    def start(self, record: dict, previous_summary: str, number: int, plan_week: Optional[dict]) -> TherapyStart: ...
    def reply(self, ref: str, text: str, history: list[dict]) -> TherapyTurn: ...
    def finish(self, ref: str, record: dict, history: list[dict], number: int) -> TherapyFinish: ...
    def alive(self, ref: str) -> bool: ...
