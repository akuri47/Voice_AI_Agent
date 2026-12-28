from __future__ import annotations

import io
import re
from datetime import UTC, datetime
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.prompts import ChatPromptTemplate

from voice_agent.config import Settings, get_settings
from voice_agent.schemas import (
    AgentGraphState,
    CallResponseType,
    ExtractedVisitDetails,
    SlotEnum,
    VisitIntent,
)

_SAFETY_KEYWORDS = (
    "burning smell",
    "burning",
    "smoke",
    "spark",
    "sparks",
    "short circuit",
    "electric shock",
    "fire",
    "gas leak",
    "jalne ki badbu",
    "jalne",
    "dhua",
    "chingari",
    "aag",
    "जलने",
    "बदबू",
    "धुआं",
    "चिंगारी",
)

_DND_KEYWORDS = (
    "do not call",
    "don't call",
    "never call",
    "stop calling",
    "dobara call mat",
    "call mat karna",
    "call mat karo",
    "दोबारा कॉल मत",
)

_CONTRADICTION_CANCEL_KEYWORDS = (
    "will not be home",
    "won't be home",
    "not be home",
    "not at home",
    "out of town",
    "ghar par nahi",
    "ghar pe nahi",
    "घर पर नहीं",
    "cancel the visit",
    "cancel visit",
    "cancel kar",
)

_HESITANT_TIME_KEYWORDS = (
    "sometime",
    "maybe",
    "kabhi bhi",
    "shayad",
    "शायद",
    "कभी भी",
)

_PERIOD_ONLY_VAGUE_KEYWORDS = (
    "after lunch",
    "दोपहर के बाद",
)

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

_SLOT_PATTERNS: list[tuple[SlotEnum, str]] = [
    (SlotEnum.MORNING, r"\b(?:0?9(?::00)?\s*(?:to|-|से|se)\s*11(?::00)?(?:\s*am)?)\b"),
    (SlotEnum.MIDDAY, r"\b(?:11(?::00)?\s*(?:to|-|से|se)\s*(?:13(?::00)?|1(?::00)?)(?:\s*pm)?)\b"),
    (SlotEnum.AFTERNOON, r"\b(?:(?:14(?::00)?|2(?::00)?)\s*(?:to|-|से|se)\s*(?:16(?::00)?|4(?::00)?)(?:\s*pm)?)\b"),
    (SlotEnum.EVENING, r"\b(?:(?:16(?::00)?|4(?::00)?)\s*(?:to|-|से|se)\s*(?:18(?::00)?|6(?::00)?)(?:\s*pm)?)\b"),
]

_HINGLISH_MARKERS = (
    "nahi", "nhi", "ke paas", "kar do", "karna", "baje", "shaam", "subah",
    "dopahar", "mera", "meri", "thanda", "ghar", "aa jana", "mujhe", "dobara",
)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _detect_language(text: str) -> str:
    if re.search(r"[\u0900-\u097F]", text):
        return "hi"
    lower = text.lower()
    if any(tok in lower for tok in _HINGLISH_MARKERS):
        return "hinglish"
    return "en"


def _detect_appliance(text: str) -> str | None:
    lower = text.lower()
    if "ac" in re.findall(r"[a-z]+", lower) or "air conditioner" in lower or "एसी" in text:
        return "AC"
    if "washing machine" in lower or "washer" in lower or "वाशिंग मशीन" in text:
        return "Washing Machine"
    if "fridge" in lower or "refrigerator" in lower or "फ्रिज" in text:
        return "Refrigerator"
    if "microwave" in lower or "माइक्रोवेव" in text:
        return "Microwave"
    return None


def _detect_canonical_slot(text: str) -> tuple[SlotEnum | None, str | None, bool]:
    normalized = text.translate(_DEVANAGARI_DIGITS)
    lower = normalized.lower()
    has_hesitant = any(k in lower or k in normalized for k in _HESITANT_TIME_KEYWORDS)

    for slot_enum, pattern in _SLOT_PATTERNS:
        match = re.search(pattern, lower)
        if match:
            raw_span = match.group(0).strip()
            if has_hesitant:
                return None, text.strip(), True
            return slot_enum, raw_span, False

    if has_hesitant or any(k in lower or k in normalized for k in _PERIOD_ONLY_VAGUE_KEYWORDS):
        return None, text.strip(), True
    return None, None, False


def _detect_landmark(text: str) -> str | None:
    patterns = [
        r"(?:landmark(?:\s+is)?|near|opposite|behind)\s+([^,.\n]+)",
        r"(?:पता\s+)?([^\n,।]+?के पास)",
        r"([^,.\n]*?(?:ke paas|mandir|metro|pharmacy|hospital|mall|block|sector)[^,.\n]*)",
    ]
    for pat in patterns:
        match = re.search(pat, text, flags=re.IGNORECASE)
        if match:
            return match.group(1).strip(" .,-।")
    return None


def heuristic_extract_details(text: str, default_appliance: str | None = None) -> ExtractedVisitDetails:
    """Deterministic fallback extractor supporting English, Hindi, and Hinglish inputs."""
    lower = text.lower()
    lang = _detect_language(text)
    appliance = _detect_appliance(text) or default_appliance
    landmark = _detect_landmark(text)
    slot, raw_time, is_ambiguous = _detect_canonical_slot(text)

    if any(k in lower or k in text for k in _DND_KEYWORDS):
        return ExtractedVisitDetails(
            language_detected=lang,
            intent=VisitIntent.DND_OPT_OUT,
            appliance_type=appliance,
            needs_human_handoff=False,
        )

    if any(k in lower or k in text for k in _SAFETY_KEYWORDS):
        return ExtractedVisitDetails(
            language_detected=lang,
            intent=VisitIntent.CONFIRM,
            appliance_type=appliance,
            appliance_problem=text.strip(),
            address_landmark=landmark,
            preferred_time_slot=slot,
            raw_time_preference=raw_time,
            is_time_ambiguous=False,
            is_urgent_safety=True,
            needs_human_handoff=True,
            missing_fields=[],
        )

    if any(k in lower or k in text for k in _CONTRADICTION_CANCEL_KEYWORDS):
        return ExtractedVisitDetails(
            language_detected=lang,
            intent=VisitIntent.CANCEL,
            appliance_type=appliance,
            needs_human_handoff=False,
        )

    if "?" in text or any(q in lower for q in ("how much", "repair cost", "price", "charge", "warranty", "kitna")):
        return ExtractedVisitDetails(
            language_detected=lang,
            intent=VisitIntent.QUESTION,
            appliance_type=appliance,
            needs_human_handoff=True,
            missing_fields=["appliance_problem", "address_landmark", "preferred_time_slot"],
        )

    intent = VisitIntent.UNCLEAR if is_ambiguous else (
        VisitIntent.RESCHEDULE if "reschedule" in lower else VisitIntent.CONFIRM
    )
    missing: list[str] = []
    if not landmark:
        missing.append("address_landmark")
    if not slot:
        missing.append("preferred_time_slot")

    problem = text.strip()
    if is_ambiguous and len(text.split()) <= 8:
        problem = None
        missing.insert(0, "appliance_problem")

    return ExtractedVisitDetails(
        language_detected=lang,
        intent=intent,
        appliance_type=appliance,
        appliance_problem=problem,
        address_landmark=landmark,
        preferred_time_slot=slot,
        raw_time_preference=raw_time,
        is_time_ambiguous=is_ambiguous,
        is_urgent_safety=False,
        needs_human_handoff=is_ambiguous,
        missing_fields=missing,
    )


class DetailAgent:
    """Follows up with confirmed/rescheduling customers in Hindi or English to extract JSON."""

    def __init__(self, llm: BaseChatModel) -> None:
        self.llm = llm
        self.prompt = ChatPromptTemplate.from_messages(
            [
                (
                    "system",
                    "You are an AI repair-booking assistant parsing a customer's Hindi, Hinglish, or English "
                    "response into ExtractedVisitDetails JSON.\n"
                    "Canonical time slots: '09:00-11:00', '11:00-13:00', '14:00-16:00', '16:00-18:00'.\n"
                    "Rules:\n"
                    "- If customer says they won't be home or wants to cancel, set intent='cancel'.\n"
                    "- If customer says 'Do not call me again' or similar opt-out, set intent='dnd_opt_out'.\n"
                    "- If customer reports burning smell, smoke, sparks, shock, or gas leak, set is_urgent_safety=true and needs_human_handoff=true.\n"
                    "- If time is vague (e.g. 'after lunch, maybe'), leave preferred_time_slot=null, set is_time_ambiguous=true, needs_human_handoff=true, intent='unclear'.\n"
                    "- If customer asks a pricing/FAQ question (e.g. 'How much will the repair cost?'), set intent='question'.",
                ),
                (
                    "human",
                    "Appliance context: {appliance_type}\nCurrent slot: {current_slot}\nCustomer reply: {user_utterance}",
                ),
            ]
        )

    def handle_turn(self, state: AgentGraphState) -> dict[str, Any]:
        """Extract structured JSON from customer reply and route to RAG, Decision, or Human Handoff."""
        utterance = (state.get("user_utterance") or "").strip()
        messages = list(state.get("messages") or [])
        if utterance:
            messages.append({"speaker": "customer", "text": utterance, "timestamp": _now_iso()})

        appliance_ctx = state.get("appliance_type") or ""
        current_slot = state.get("current_slot") or ""

        # Deterministic high-priority guards first (DND, urgent safety, explicit contradiction)
        guard_details = heuristic_extract_details(utterance, default_appliance=appliance_ctx or None)

        if guard_details.intent == VisitIntent.DND_OPT_OUT:
            reply = (
                "Understood. I have marked your number on our Do-Not-Call list and cancelled "
                "all automated follow-up calls for tomorrow."
            )
            messages.append({"speaker": "agent", "text": reply, "timestamp": _now_iso()})
            return {
                "messages": messages,
                "call_outcome": CallResponseType.DND_OPT_OUT.value,
                "extracted_details": guard_details.model_dump(mode="json"),
                "agent_reply": reply,
                "human_handoff": False,
                "next_step": "decision",
            }

        if guard_details.is_urgent_safety:
            reply = (
                "SAFETY ALERT: Please switch off and unplug the appliance immediately for your safety. "
                "I am escalating this urgent issue to a human specialist right away."
            )
            messages.append({"speaker": "agent", "text": reply, "timestamp": _now_iso()})
            return {
                "messages": messages,
                "extracted_details": guard_details.model_dump(mode="json"),
                "agent_reply": reply,
                "human_handoff": True,
                "handoff_reason": "Customer reported urgent safety hazard (burning smell / electrical risk).",
                "decision_reason": "Urgent safety hazard reported; advised unplugging and escalated immediately to human supervisor.",
                "next_step": "human_handoff",
            }

        # Run LangChain structured output extraction
        try:
            chain = self.prompt | self.llm.with_structured_output(ExtractedVisitDetails)
            raw_result = chain.invoke(
                {
                    "appliance_type": appliance_ctx or "Unknown",
                    "current_slot": current_slot or "Unknown",
                    "user_utterance": utterance,
                }
            )
            if isinstance(raw_result, ExtractedVisitDetails):
                details = raw_result
            elif isinstance(raw_result, dict):
                details = ExtractedVisitDetails.model_validate(raw_result)
            else:
                raise ValueError(f"Structured LLM returned invalid type: {type(raw_result).__name__}")
        except Exception as exc:
            if state.get("strict_error_mode"):
                raise
            reply = "I hit a temporary processing issue capturing your details, so I'm transferring you to a human agent."
            messages.append({"speaker": "agent", "text": reply, "timestamp": _now_iso()})
            return {
                "messages": messages,
                "agent_reply": reply,
                "human_handoff": True,
                "handoff_reason": f"Detail extraction failed: {type(exc).__name__}",
                "decision_reason": f"LLM extraction error ({type(exc).__name__}); safely handed off to human.",
                "next_step": "human_handoff",
            }

        # Merge deterministic safety/DND/contradiction overrides in case an LLM under-flagged them
        if guard_details.intent == VisitIntent.CANCEL and details.intent != VisitIntent.DND_OPT_OUT:
            details.intent = VisitIntent.CANCEL
        if guard_details.is_time_ambiguous and details.preferred_time_slot is None:
            details.is_time_ambiguous = True
            details.needs_human_handoff = True
            details.intent = VisitIntent.UNCLEAR

        serialized = details.model_dump(mode="json")

        if details.is_urgent_safety:
            reply = (
                "SAFETY ALERT: Please switch off and unplug the appliance immediately. "
                "Passing your urgent request to a human specialist right away."
            )
            messages.append({"speaker": "agent", "text": reply, "timestamp": _now_iso()})
            out: dict[str, Any] = {
                "messages": messages,
                "extracted_details": serialized,
                "agent_reply": reply,
                "human_handoff": True,
                "handoff_reason": "Urgent appliance safety issue reported.",
                "decision_reason": "Urgent safety hazard flagged; advised unplugging and escalated to human.",
                "next_step": "human_handoff",
            }
            if details.intent == VisitIntent.DND_OPT_OUT:
                out["call_outcome"] = CallResponseType.DND_OPT_OUT.value
            return out

        if details.intent == VisitIntent.DND_OPT_OUT:
            reply = (
                "Understood. I have marked your number on our Do-Not-Call list and cancelled "
                "all automated follow-up calls for tomorrow."
            )
            messages.append({"speaker": "agent", "text": reply, "timestamp": _now_iso()})
            return {
                "messages": messages,
                "call_outcome": CallResponseType.DND_OPT_OUT.value,
                "extracted_details": serialized,
                "agent_reply": reply,
                "human_handoff": False,
                "next_step": "decision",
            }

        if details.intent == VisitIntent.CANCEL:
            reply = (
                "Got it—since you will not be home tomorrow, I have cancelled your booked visit "
                "and opened the slot for our waiting list."
            )
            messages.append({"speaker": "agent", "text": reply, "timestamp": _now_iso()})
            return {
                "messages": messages,
                "call_outcome": CallResponseType.CANCELLED.value,
                "extracted_details": serialized,
                "agent_reply": reply,
                "next_step": "decision",
            }

        if details.intent == VisitIntent.QUESTION:
            return {
                "messages": messages,
                "extracted_details": serialized,
                "next_step": "rag",
            }

        if details.is_time_ambiguous or details.intent == VisitIntent.UNCLEAR:
            reply = (
                "Your preferred timing and visit details are a bit unclear. Let me pass this to a "
                "human coordinator to confirm an exact 2-hour slot with you."
            )
            messages.append({"speaker": "agent", "text": reply, "timestamp": _now_iso()})
            return {
                "messages": messages,
                "extracted_details": serialized,
                "agent_reply": reply,
                "human_handoff": True,
                "handoff_reason": "Unclear time preference or missing visit details.",
                "next_step": "decision",
            }

        return {
            "messages": messages,
            "extracted_details": serialized,
            "next_step": "decision",
        }


def transcribe_audio(
    audio_bytes: bytes,
    mime_type: str = "audio/wav",
    settings: Settings | None = None,
) -> str:
    """Transcribe customer Hindi/English speech bytes to text via OpenAI Whisper or Gemini."""
    cfg = settings or get_settings()
    if cfg.use_mock_llm:
        raise RuntimeError("Audio transcription requires a live OPENAI_API_KEY or GOOGLE_API_KEY.")

    if cfg.openai_api_key:
        from openai import OpenAI

        client = OpenAI(api_key=cfg.openai_api_key)
        ext = "wav" if "wav" in mime_type else "webm"
        buf = io.BytesIO(audio_bytes)
        buf.name = f"customer_audio.{ext}"
        transcript = client.audio.transcriptions.create(model="whisper-1", file=buf)
        return transcript.text.strip()

    if cfg.google_api_key:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=cfg.google_api_key)
        resp = client.models.generate_content(
            model=cfg.llm_model or "gemini-3.5-flash-lite",
            contents=[
                "Transcribe this customer speech in its spoken language (Hindi, Hinglish, or English). Return only the transcript.",
                types.Part.from_bytes(data=audio_bytes, mime_type=mime_type),
            ],
        )
        return (resp.text or "").strip()

    raise ValueError("No speech-capable API key configured (set OPENAI_API_KEY or GOOGLE_API_KEY).")
