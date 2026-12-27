from __future__ import annotations

from enum import Enum
from typing import Any, Literal, TypedDict

from pydantic import BaseModel, Field, field_validator


class SlotEnum(str, Enum):
    """Canonical technician appointment slots for tomorrow."""

    MORNING = "09:00-11:00"
    MIDDAY = "11:00-13:00"
    AFTERNOON = "14:00-16:00"
    EVENING = "16:00-18:00"


class CallResponseType(str, Enum):
    """Recorded IVR / initial call response types saved to PostgreSQL."""

    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    RESCHEDULE = "reschedule"
    NO_ANSWER = "no_answer"
    WRONG_KEY = "wrong_key"
    DND_OPT_OUT = "dnd_opt_out"


class VisitIntent(str, Enum):
    """Normalized customer intent inferred from free text or speech."""

    CONFIRM = "confirm"
    RESCHEDULE = "reschedule"
    CANCEL = "cancel"
    DND_OPT_OUT = "dnd_opt_out"
    QUESTION = "question"
    UNCLEAR = "unclear"


class ExtractedVisitDetails(BaseModel):
    """Structured JSON extracted by DetailAgent from Hindi, Hinglish, or English replies."""

    language_detected: Literal["en", "hi", "hinglish"] = "en"
    intent: VisitIntent
    appliance_type: str | None = None
    appliance_problem: str | None = None
    address_landmark: str | None = None
    preferred_time_slot: SlotEnum | None = None
    raw_time_preference: str | None = None
    is_time_ambiguous: bool = False
    is_urgent_safety: bool = False
    needs_human_handoff: bool = False
    missing_fields: list[str] = Field(default_factory=list)


class RAGResult(BaseModel):
    """Grounded FAQ and pricing retrieval output."""

    question: str
    found: bool
    answer: str
    matched_sources: list[str] = Field(default_factory=list)
    requires_human_handoff: bool = False


class DecisionResult(BaseModel):
    """Final scheduling or escalation decision with mandatory one-line reason."""

    action: str
    final_status: str
    assigned_technician_id: str | None = None
    assigned_slot: SlotEnum | None = None
    waitlist_promoted_id: str | None = None
    human_handoff: bool = False
    handoff_reason: str | None = None
    decision_reason: str
    alternatives_offered: list[str] = Field(default_factory=list)

    @field_validator("decision_reason")
    @classmethod
    def _validate_non_empty_reason(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("decision_reason must be a non-empty one-line explanation")
        return cleaned


class AgentGraphState(TypedDict, total=False):
    """Shared state passed across LangGraph nodes."""

    call_id: str
    visit_id: str
    customer_id: str
    customer_name: str
    language: str
    visit_date: str
    current_slot: str
    appliance_type: str
    dtmf_input: str | None
    dtmf_retries: int
    user_utterance: str | None
    messages: list[dict[str, Any]]
    call_outcome: str | None
    extracted_details: dict[str, Any] | None
    rag_result: dict[str, Any] | None
    decision_result: dict[str, Any] | None
    agent_reply: str
    human_handoff: bool
    handoff_reason: str | None
    decision_reason: str
    next_step: str
    trace_id: str | None
    strict_error_mode: bool
