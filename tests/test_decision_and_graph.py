from pathlib import Path

import pytest

from tests.fakes import create_seeded_repos
from voice_agent.config import Settings, build_chat_model
from voice_agent.graph.workflow import build_voice_agent_graph, run_visit_workflow
from voice_agent.rag.faq_retriever import FAQKnowledgeBase


def _setup_graph(force_error: bool = False):
    pg_repo, mongo_repo, state, tomorrow = create_seeded_repos()
    llm = build_chat_model(Settings(_env_file=None, use_mock_llm=True), force_error=force_error)
    faq_kb = FAQKnowledgeBase(Path("data/faq_and_pricing.md"))
    graph = build_voice_agent_graph(pg_repo, mongo_repo, faq_kb, llm)
    return graph, pg_repo, mongo_repo, state, tomorrow


def test_graph_exports_mermaid_diagram():
    graph, *_ = _setup_graph()
    mermaid = graph.get_graph().draw_mermaid()
    assert "calling_node" in mermaid
    assert "detail_node" in mermaid
    assert "rag_node" in mermaid
    assert "decision_node" in mermaid
    assert "human_handoff_node" in mermaid


def test_happy_path_reschedule_and_mongo_persistence():
    graph, pg_repo, mongo_repo, state, _ = _setup_graph()
    ctx = pg_repo.get_visit_context("V1")
    result = run_visit_workflow(
        graph,
        {
            **ctx,
            "call_id": "CALL-HAPPY",
            "dtmf_input": "3",
            "user_utterance": "AC not cooling, near Indiranagar Metro, please come 14:00-16:00.",
        },
    )
    assert result["human_handoff"] is False
    assert state["visits"]["V1"]["status"] == "rescheduled"
    assert state["final_schedule"]["V1"]["time_slot"] == "14:00-16:00"
    assert state["final_schedule"]["V1"]["technician_id"] == "T3"
    assert result["decision_reason"]
    assert mongo_repo.get_sample_document("call_transcripts") is not None
    assert mongo_repo.get_sample_document("extracted_details") is not None


def test_case3_press1_then_not_home_cancels_and_backfills_waitlist():
    graph, pg_repo, mongo_repo, state, _ = _setup_graph()
    ctx = pg_repo.get_visit_context("V1")
    result = run_visit_workflow(
        graph,
        {
            **ctx,
            "call_id": "CALL-CASE3",
            "dtmf_input": "1",
            "user_utterance": "Actually, I will not be home",
        },
    )
    assert result["human_handoff"] is False
    assert state["visits"]["V1"]["status"] == "cancelled"
    # W1 (AC, priority 1) matches T1's freed 09:00-11:00 slot
    assert state["waiting_list"]["W1"]["status"] == "assigned"
    assert result["decision_result"]["waitlist_promoted_id"] == "W1"


def test_case5_full_slot_prevents_double_booking_and_offers_alternatives():
    graph, pg_repo, _, state, _ = _setup_graph()
    # V7 currently in 14:00-16:00 (Refrigerator) asks to move into 09:00-11:00 (FULL across T1, T2, T3)
    ctx = pg_repo.get_visit_context("V7")
    result = run_visit_workflow(
        graph,
        {
            **ctx,
            "call_id": "CALL-CASE5",
            "dtmf_input": "3",
            "user_utterance": "Refrigerator door seal loose, near TDI Mall, move to 9 to 11 AM.",
        },
    )
    assert result["human_handoff"] is True
    assert result["decision_result"]["alternatives_offered"]
    # V7's original slot wasn't corrupted and 09:00-11:00 still has only 3 scheduled visits
    morning_scheduled = [
        fs for fs in state["final_schedule"].values()
        if fs["time_slot"] == "09:00-11:00" and fs["status"] == "scheduled"
    ]
    assert len(morning_scheduled) == 3


def test_case6_and_case7_log_human_handoff_in_mongodb():
    graph, pg_repo, mongo_repo, *_ = _setup_graph()
    ctx6 = pg_repo.get_visit_context("V5")
    r6 = run_visit_workflow(
        graph,
        {
            **ctx6,
            "call_id": "CALL-CASE6",
            "dtmf_input": "1",
            "user_utterance": "There is a burning smell from my microwave",
        },
    )
    assert r6["human_handoff"] is True

    ctx7 = pg_repo.get_visit_context("V8")
    r7 = run_visit_workflow(
        graph,
        {
            **ctx7,
            "call_id": "CALL-CASE7",
            "dtmf_input": "1",
            "user_utterance": "How much will the repair cost?",
        },
    )
    assert r7["human_handoff"] is True
    assert r7["rag_result"]["found"] is False

    handoffs = mongo_repo.get_human_handoff_cases()
    assert len(handoffs) == 2


def test_llm_failure_routes_to_human_handoff_gracefully():
    graph, pg_repo, mongo_repo, state, _ = _setup_graph(force_error=True)
    ctx = pg_repo.get_visit_context("V4")

    # Resilient mode: degrades gracefully to human handoff without crashing or corrupting Postgres
    res = run_visit_workflow(
        graph,
        {
            **ctx,
            "call_id": "CALL-ERR-SAFE",
            "dtmf_input": "1",
            "user_utterance": "Water dripping from indoor unit, behind Cool Joint, 11 to 1",
            "strict_error_mode": False,
        },
    )
    assert res["human_handoff"] is True
    assert state["visits"]["V4"]["status"] == "human_handoff"
    assert mongo_repo.get_human_handoff_cases()

    # Strict mode: raises exception cleanly so LangSmith records a failed Error trace
    with pytest.raises(RuntimeError, match="Simulated LLM failure"):
        run_visit_workflow(
            graph,
            {
                **ctx,
                "call_id": "CALL-ERR-TRACE",
                "dtmf_input": "1",
                "user_utterance": "Water dripping from indoor unit, behind Cool Joint, 11 to 1",
                "strict_error_mode": True,
            },
        )
