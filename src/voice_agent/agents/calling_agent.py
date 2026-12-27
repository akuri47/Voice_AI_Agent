from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from voice_agent.schemas import AgentGraphState, CallResponseType

CALLING_PROMPT = "Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to reschedule."

_DND_PHRASES = (
    "do not call",
    "don't call",
    "never call",
    "stop calling",
    "dobara call mat",
    "call mat karna",
    "call mat karo",
)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _is_dnd(text: str | None) -> bool:
    if not text:
        return False
    lower = text.lower()
    return any(p in lower for p in _DND_PHRASES)


class CallingAgent:
    """Outbound IVR confirmation agent handling keys 1/2/3, wrong key, no answer, and DND."""

    def __init__(self, max_retries: int = 2) -> None:
        self.max_retries = max_retries

    def handle_turn(self, state: AgentGraphState) -> dict[str, Any]:
        """Process customer DTMF or no-answer event and return updated state fields."""
        messages = list(state.get("messages") or [])
        if not any(m.get("text") == CALLING_PROMPT for m in messages):
            messages.append({"speaker": "agent", "text": CALLING_PROMPT, "timestamp": _now_iso()})

        raw_dtmf = state.get("dtmf_input")
        dtmf = str(raw_dtmf).strip() if raw_dtmf is not None else ""
        utterance = state.get("user_utterance")
        retries = int(state.get("dtmf_retries") or 0)

        # Verbal DND opt-out preempts IVR choices
        if _is_dnd(utterance):
            reply = (
                "I understand and apologize for the disturbance. I have added your number to our "
                "Do-Not-Call list and cancelled automated follow-ups."
            )
            messages.append({"speaker": "customer", "text": utterance, "timestamp": _now_iso()})
            messages.append({"speaker": "agent", "text": reply, "timestamp": _now_iso()})
            return {
                "messages": messages,
                "call_outcome": CallResponseType.DND_OPT_OUT.value,
                "agent_reply": reply,
                "human_handoff": False,
                "next_step": "decision",
            }

        if dtmf == "1":
            reply = (
                "Thank you for pressing 1 to confirm tomorrow's visit. Could you please tell me your "
                "appliance problem, nearby landmark, and preferred time slot (in Hindi or English)?"
            )
            messages.append({"speaker": "customer", "dtmf": "1", "text": "Pressed 1", "timestamp": _now_iso()})
            messages.append({"speaker": "agent", "text": reply, "timestamp": _now_iso()})
            return {
                "messages": messages,
                "call_outcome": CallResponseType.CONFIRMED.value,
                "agent_reply": reply,
                "next_step": "detail",
            }

        if dtmf == "2":
            reply = (
                "Thank you for letting us know. Tomorrow's visit has been cancelled and your slot "
                "will be offered to a customer on our waiting list."
            )
            messages.append({"speaker": "customer", "dtmf": "2", "text": "Pressed 2", "timestamp": _now_iso()})
            messages.append({"speaker": "agent", "text": reply, "timestamp": _now_iso()})
            return {
                "messages": messages,
                "call_outcome": CallResponseType.CANCELLED.value,
                "agent_reply": reply,
                "next_step": "decision",
            }

        if dtmf == "3":
            reply = (
                "Sure, let's reschedule your visit. Please share the appliance problem, nearby landmark, "
                "and your preferred time slot (09:00-11:00, 11:00-13:00, 14:00-16:00, or 16:00-18:00) "
                "in Hindi or English."
            )
            messages.append({"speaker": "customer", "dtmf": "3", "text": "Pressed 3", "timestamp": _now_iso()})
            messages.append({"speaker": "agent", "text": reply, "timestamp": _now_iso()})
            return {
                "messages": messages,
                "call_outcome": CallResponseType.RESCHEDULE.value,
                "agent_reply": reply,
                "next_step": "detail",
            }

        if dtmf == "" or dtmf.lower() == "no_answer":
            reply = "No answer from customer. Visit marked unconfirmed and queued for callback before dispatch."
            messages.append({"speaker": "customer", "dtmf": "no_answer", "text": "[No Answer]", "timestamp": _now_iso()})
            messages.append({"speaker": "agent", "text": reply, "timestamp": _now_iso()})
            return {
                "messages": messages,
                "call_outcome": CallResponseType.NO_ANSWER.value,
                "agent_reply": reply,
                "human_handoff": False,
                "next_step": "decision",
            }

        # Invalid DTMF key (e.g., pressed 7)
        retries += 1
        messages.append({"speaker": "customer", "dtmf": dtmf, "text": f"Pressed {dtmf}", "timestamp": _now_iso()})
        if retries >= self.max_retries:
            reply = (
                f"You pressed '{dtmf}', which is not a valid option. Since we couldn't capture a valid "
                "keypad choice, I'm passing your booking to a human agent to assist you."
            )
            messages.append({"speaker": "agent", "text": reply, "timestamp": _now_iso()})
            return {
                "messages": messages,
                "call_outcome": CallResponseType.WRONG_KEY.value,
                "dtmf_retries": retries,
                "agent_reply": reply,
                "human_handoff": True,
                "handoff_reason": f"Customer pressed invalid key '{dtmf}' {retries} times.",
                "next_step": "decision",
            }

        reply = (
            f"Sorry, '{dtmf}' is not a valid option. Please press 1 to confirm tomorrow's visit, "
            "2 to cancel, or 3 to reschedule."
        )
        messages.append({"speaker": "agent", "text": reply, "timestamp": _now_iso()})
        return {
            "messages": messages,
            "call_outcome": CallResponseType.WRONG_KEY.value,
            "dtmf_retries": retries,
            "agent_reply": reply,
            "next_step": "await_dtmf",
        }
