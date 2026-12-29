from pathlib import Path
from typing import Any

import pytest
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel

from tests.fakes import create_seeded_repos
from voice_agent.agents.detail_agent import DetailAgent, heuristic_extract_details
from voice_agent.config import Settings
from voice_agent.graph.workflow import build_voice_agent_graph, run_visit_workflow
from voice_agent.rag.faq_retriever import FAQKnowledgeBase
from voice_agent.schemas import ExtractedVisitDetails, SlotEnum, VisitIntent


class _StubStructuredLLM(BaseChatModel):
    result: Any = None
    error: Exception | None = None

    @property
    def _llm_type(self) -> str:
        return "stub-structured-llm"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        if self.error:
            raise self.error
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content="ok"))])

    def with_structured_output(self, schema: type[BaseModel], **kwargs: Any) -> Any:
        def _run(_inp: Any) -> Any:
            if self.error:
                raise self.error
            return self.result

        return RunnableLambda(_run)


def test_critical1_post_llm_dnd_opt_out_sets_call_outcome_and_marks_dnd():
    llm = _StubStructuredLLM(
        result=ExtractedVisitDetails(
            language_detected="en",
            intent=VisitIntent.DND_OPT_OUT,
        )
    )
    agent = DetailAgent(llm)
    out = agent.handle_turn(
        {
            "visit_id": "V1",
            "appliance_type": "AC",
            "call_outcome": "confirmed",
            "user_utterance": "Please remove my number from your calling list",
        }
    )
    assert out["call_outcome"] == "dnd_opt_out"
    assert out["next_step"] == "decision"


def test_critical2_urgent_safety_preempts_question_post_llm():
    llm = _StubStructuredLLM(
        result=ExtractedVisitDetails(
            language_detected="en",
            intent=VisitIntent.QUESTION,
            is_urgent_safety=True,
            needs_human_handoff=True,
        )
    )
    agent = DetailAgent(llm)
    out = agent.handle_turn(
        {
            "visit_id": "V5",
            "appliance_type": "Microwave",
            "call_outcome": "confirmed",
            "user_utterance": "Wire melted inside, how much will fixing it cost?",
        }
    )
    assert out["next_step"] == "human_handoff"
    assert out["human_handoff"] is True
    assert "unplug" in out["agent_reply"].lower() or "switch off" in out["agent_reply"].lower()


def test_critical3_null_llm_output_and_rag_error_fallback_gracefully():
    pg_repo, mongo_repo, state, _ = create_seeded_repos()
    null_llm = _StubStructuredLLM(result=None)
    faq_kb = FAQKnowledgeBase(Path("data/faq_and_pricing.md"))
    graph = build_voice_agent_graph(pg_repo, mongo_repo, faq_kb, null_llm)
    ctx = pg_repo.get_visit_context("V1")

    res = run_visit_workflow(
        graph,
        {
            **ctx,
            "call_id": "CALL-NULL-LLM",
            "dtmf_input": "1",
            "user_utterance": "AC not cooling, near Indiranagar, 14:00-16:00",
            "strict_error_mode": False,
        },
    )
    assert res["human_handoff"] is True
    assert state["visits"]["V1"]["status"] == "human_handoff"

    # RAG LLM failure fallback (non-strict) and re-raise (strict)
    err_llm = _StubStructuredLLM(error=RuntimeError("RAG timeout"))
    rag_with_err = FAQKnowledgeBase(Path("data/faq_and_pricing.md"), llm=err_llm)
    rag_res = rag_with_err.answer_question("What is the inspection visiting charge?", strict_error_mode=False)
    assert rag_res.found is False
    assert rag_res.requires_human_handoff is True

    with pytest.raises(RuntimeError, match="RAG timeout"):
        rag_with_err.answer_question("What is the inspection visiting charge?", strict_error_mode=True)


def test_critical4_and_important5_atomic_cancel_backfill_and_skips_dnd_waitlist():
    pg_repo, _, state, _ = create_seeded_repos()
    # Mark W1's customer (CUST-11) as do_not_call=True -> W1 must be skipped even for AC T1 slot!
    state["customers"]["CUST-11"]["do_not_call"] = True
    # Add W5 AC priority 5 who is not DND? Or check W1 is NOT promoted on V1 (T1: AC/Refrig)
    res = pg_repo.cancel_or_dnd_and_backfill(
        visit_id="V1",
        customer_id="CUST-1",
        is_dnd=False,
        reason="Customer cancelled visit.",
    )
    assert state["visits"]["V1"]["status"] == "cancelled"
    assert state["final_schedule"]["V1"]["status"] == "cancelled"
    # Since W1 is DND and W2/W3/W4 are Washing Machine/Refrig/Microwave, W3 (Refrigerator) matches T1!
    assert res["promoted"] is not None
    assert res["promoted"]["waitlist_id"] == "W3"
    assert state["waiting_list"]["W1"]["status"] == "waiting"


def test_important6_known_faq_does_not_silently_reassign_visit():
    pg_repo, mongo_repo, state, _ = create_seeded_repos()
    faq_kb = FAQKnowledgeBase(Path("data/faq_and_pricing.md"))
    from voice_agent.config import build_chat_model

    llm = build_chat_model(Settings(_env_file=None, use_mock_llm=True))
    graph = build_voice_agent_graph(pg_repo, mongo_repo, faq_kb, llm)

    ctx = pg_repo.get_visit_context("V7")
    res = run_visit_workflow(
        graph,
        {
            **ctx,
            "call_id": "CALL-FAQ-ONLY",
            "dtmf_input": "3",
            "user_utterance": "What is the inspection visiting charge?",
        },
    )
    assert res["rag_result"]["found"] is True
    assert "299" in res["agent_reply"]
    # Visit V7 must remain on T1 with status booked (not silently reassigned to T3!)
    assert state["visits"]["V7"]["assigned_technician_id"] == "T1"
    assert state["visits"]["V7"]["status"] == "booked"
    assert state["final_schedule"]["V7"]["technician_id"] == "T1"


def test_important7_rag_cost_precheck_precision_and_cancellation_fee():
    kb = FAQKnowledgeBase(Path("data/faq_and_pricing.md"))

    motor = kb.answer_question("How much does a washing machine drain motor replacement cost?")
    assert motor.found is False
    assert motor.requires_human_handoff is True

    estimate = kb.answer_question("What is the total bill estimate for repairing my AC?")
    assert estimate.found is False
    assert estimate.requires_human_handoff is True

    cancel = kb.answer_question("What is the cancellation fee?")
    assert cancel.found is True
    assert "free" in cancel.answer.lower()


def test_important8_concrete_slots_with_after_lunch_devanagari_and_24h():
    d1 = heuristic_extract_details("कल दोपहर के बाद 2 से 4 बजे आ जाना, फ्रिज खराब है")
    assert d1.preferred_time_slot == SlotEnum.AFTERNOON
    assert d1.is_time_ambiguous is False

    d2 = heuristic_extract_details("Come after lunch, 2 to 4 PM")
    assert d2.preferred_time_slot == SlotEnum.AFTERNOON
    assert d2.is_time_ambiguous is False

    d3 = heuristic_extract_details("कल दोपहर २ से ४ बजे आ जाइए")
    assert d3.preferred_time_slot == SlotEnum.AFTERNOON
    assert d3.is_time_ambiguous is False

    d4 = heuristic_extract_details("Please come 14:00 to 16:00 near Metro Gate")
    assert d4.preferred_time_slot == SlotEnum.AFTERNOON
    assert d4.raw_time_preference == "14:00 to 16:00"


def test_important9_dnd_enforced_at_graph_entry():
    pg_repo, mongo_repo, state, _ = create_seeded_repos()
    from voice_agent.config import build_chat_model

    llm = build_chat_model(Settings(_env_file=None, use_mock_llm=True))
    faq_kb = FAQKnowledgeBase(Path("data/faq_and_pricing.md"))
    graph = build_voice_agent_graph(pg_repo, mongo_repo, faq_kb, llm)

    state["customers"]["CUST-10"]["do_not_call"] = True
    ctx = pg_repo.get_visit_context("V10")
    before_responses = len(state["call_responses"])

    res = run_visit_workflow(graph, {**ctx, "call_id": "CALL-DND-BLOCKED", "dtmf_input": "1"})
    assert res["call_outcome"] == "dnd_blocked"
    assert len(state["call_responses"]) == before_responses


def test_important11_settings_expose_timeout_and_retries():
    s = Settings(_env_file=None, use_mock_llm=True)
    assert s.llm_timeout_seconds == 15
    assert s.llm_max_retries == 1
