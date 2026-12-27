from voice_agent.agents.calling_agent import CALLING_PROMPT, CallingAgent
from voice_agent.schemas import CallResponseType


def test_calling_prompt_matches_assignment_verbatim():
    assert CALLING_PROMPT == "Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to reschedule."


def test_calling_agent_press_1_routes_to_detail():
    agent = CallingAgent()
    out = agent.handle_turn({"visit_id": "V1", "customer_name": "Aarav", "dtmf_input": "1"})
    assert out["call_outcome"] == CallResponseType.CONFIRMED.value
    assert out["next_step"] == "detail"
    assert "problem" in out["agent_reply"].lower()


def test_calling_agent_press_2_routes_to_decision():
    agent = CallingAgent()
    out = agent.handle_turn({"visit_id": "V1", "customer_name": "Aarav", "dtmf_input": "2"})
    assert out["call_outcome"] == CallResponseType.CANCELLED.value
    assert out["next_step"] == "decision"


def test_calling_agent_press_3_routes_to_detail():
    agent = CallingAgent()
    out = agent.handle_turn({"visit_id": "V1", "customer_name": "Aarav", "dtmf_input": "3"})
    assert out["call_outcome"] == CallResponseType.RESCHEDULE.value
    assert out["next_step"] == "detail"


def test_calling_agent_wrong_key_7_saves_and_retries_then_escalates():
    agent = CallingAgent(max_retries=2)
    first = agent.handle_turn({"visit_id": "V1", "dtmf_input": "7", "dtmf_retries": 0})
    assert first["call_outcome"] == CallResponseType.WRONG_KEY.value
    assert first["dtmf_retries"] == 1
    assert first["next_step"] == "await_dtmf"
    assert "1" in first["agent_reply"] and "2" in first["agent_reply"] and "3" in first["agent_reply"]

    second = agent.handle_turn({"visit_id": "V1", "dtmf_input": "7", "dtmf_retries": 1})
    assert second["call_outcome"] == CallResponseType.WRONG_KEY.value
    assert second["dtmf_retries"] == 2
    assert second["next_step"] == "decision"
    assert second["human_handoff"] is True


def test_calling_agent_no_answer_routes_to_decision():
    agent = CallingAgent()
    out = agent.handle_turn({"visit_id": "V2", "dtmf_input": "no_answer"})
    assert out["call_outcome"] == CallResponseType.NO_ANSWER.value
    assert out["next_step"] == "decision"


def test_calling_agent_verbal_dnd_opt_out():
    agent = CallingAgent()
    out = agent.handle_turn({"visit_id": "V8", "dtmf_input": None, "user_utterance": "Do not call me again"})
    assert out["call_outcome"] == CallResponseType.DND_OPT_OUT.value
    assert out["next_step"] == "decision"
