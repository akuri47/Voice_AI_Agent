from voice_agent.agents.detail_agent import DetailAgent
from voice_agent.config import Settings, build_chat_model
from voice_agent.schemas import SlotEnum, VisitIntent


def _detail_agent():
    llm = build_chat_model(Settings(_env_file=None, use_mock_llm=True))
    return DetailAgent(llm)


def test_hindi_and_hinglish_detail_extraction():
    agent = _detail_agent()

    hi_out = agent.handle_turn(
        {
            "visit_id": "V6",
            "appliance_type": "Washing Machine",
            "call_outcome": "confirmed",
            "user_utterance": "मेरी वाशिंग मशीन का पानी नहीं निकल रहा, पता राम मंदिर के पास, सुबह 11 से 1 बजे",
        }
    )
    hi_details = hi_out["extracted_details"]
    assert hi_details["language_detected"] == "hi"
    assert hi_details["preferred_time_slot"] == SlotEnum.MIDDAY.value
    assert hi_details["address_landmark"] is not None
    assert hi_out["next_step"] == "decision"

    hinglish_out = agent.handle_turn(
        {
            "visit_id": "V1",
            "appliance_type": "AC",
            "call_outcome": "reschedule",
            "user_utterance": "AC thanda nahi kar raha, Metro Pillar 42 ke paas, shaam 4 se 6 baje",
        }
    )
    hinglish_details = hinglish_out["extracted_details"]
    assert hinglish_details["language_detected"] == "hinglish"
    assert hinglish_details["preferred_time_slot"] == SlotEnum.EVENING.value
    assert hinglish_out["next_step"] == "decision"


def test_case3_contradiction_not_at_home_overrides_confirm():
    agent = _detail_agent()
    out = agent.handle_turn(
        {
            "visit_id": "V1",
            "appliance_type": "AC",
            "call_outcome": "confirmed",
            "user_utterance": "Actually, I will not be home",
        }
    )
    assert out["extracted_details"]["intent"] == VisitIntent.CANCEL.value
    assert out["call_outcome"] == "cancelled"
    assert out["next_step"] == "decision"


def test_case3_explicit_contradiction_cancels_even_if_llm_errors():
    failing_llm = build_chat_model(Settings(_env_file=None, use_mock_llm=True), force_error=True)
    agent = DetailAgent(failing_llm)
    out = agent.handle_turn(
        {
            "visit_id": "V1",
            "appliance_type": "AC",
            "call_outcome": "confirmed",
            "user_utterance": "Actually, I will not be home",
            "strict_error_mode": False,
        }
    )
    assert out["extracted_details"]["intent"] == VisitIntent.CANCEL.value
    assert out["call_outcome"] == "cancelled"
    assert out["next_step"] == "decision"


def test_case4_vague_after_lunch_maybe():
    agent = _detail_agent()
    out = agent.handle_turn(
        {
            "visit_id": "V4",
            "appliance_type": "AC",
            "call_outcome": "reschedule",
            "user_utterance": "Come sometime after lunch, maybe",
        }
    )
    assert out["extracted_details"]["is_time_ambiguous"] is True
    assert out["extracted_details"]["needs_human_handoff"] is True
    assert out["next_step"] == "decision"


def test_case6_burning_smell_urgent_safety():
    agent = _detail_agent()
    out = agent.handle_turn(
        {
            "visit_id": "V5",
            "appliance_type": "Microwave",
            "call_outcome": "confirmed",
            "user_utterance": "There is a burning smell from the appliance",
        }
    )
    assert out["extracted_details"]["is_urgent_safety"] is True
    assert out["human_handoff"] is True
    assert "unplug" in out["agent_reply"].lower() or "switch off" in out["agent_reply"].lower()
    assert out["next_step"] == "human_handoff"


def test_case7_cost_question_routes_to_rag():
    agent = _detail_agent()
    out = agent.handle_turn(
        {
            "visit_id": "V7",
            "appliance_type": "Refrigerator",
            "call_outcome": "confirmed",
            "user_utterance": "How much will the repair cost?",
        }
    )
    assert out["extracted_details"]["intent"] == VisitIntent.QUESTION.value
    assert out["next_step"] == "rag"


def test_case8_dnd_opt_out():
    agent = _detail_agent()
    out = agent.handle_turn(
        {
            "visit_id": "V9",
            "appliance_type": "AC",
            "call_outcome": "confirmed",
            "user_utterance": "Do not call me again",
        }
    )
    assert out["extracted_details"]["intent"] == VisitIntent.DND_OPT_OUT.value
    assert out["call_outcome"] == "dnd_opt_out"
    assert out["next_step"] == "decision"
