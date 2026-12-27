from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from langchain_core.language_models.chat_models import BaseChatModel
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from voice_agent.agents.calling_agent import CallingAgent
from voice_agent.agents.decision_agent import DecisionAgent
from voice_agent.agents.detail_agent import DetailAgent
from voice_agent.db.mongo import MongoRepository
from voice_agent.db.postgres import PostgresRepository
from voice_agent.rag.faq_retriever import FAQKnowledgeBase
from voice_agent.schemas import AgentGraphState


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _persist_mongo_artifacts(mongo_repo: MongoRepository, state: AgentGraphState) -> None:
    call_id = state.get("call_id") or f"CALL-{uuid4().hex[:8]}"
    visit_id = state.get("visit_id", "")
    customer_id = state.get("customer_id", "")
    decision = state.get("decision_result") or {}
    extracted = state.get("extracted_details")

    mongo_repo.save_call_transcript(
        {
            "call_id": call_id,
            "visit_id": visit_id,
            "customer_id": customer_id,
            "language": (extracted or {}).get("language_detected") or state.get("language", "en"),
            "turns": state.get("messages") or [],
            "outcome": state.get("call_outcome"),
            "human_handoff": bool(state.get("human_handoff")),
        }
    )
    if extracted is not None:
        mongo_repo.save_extracted_details(
            {
                "call_id": call_id,
                "visit_id": visit_id,
                "customer_id": customer_id,
                "raw_text": state.get("user_utterance"),
                "extracted_json": extracted,
            }
        )
    mongo_repo.save_decision_log(
        {
            "call_id": call_id,
            "visit_id": visit_id,
            "customer_id": customer_id,
            "action": decision.get("action", "ESCALATED" if state.get("human_handoff") else "COMPLETED"),
            "final_status": decision.get("final_status"),
            "assigned_technician_id": decision.get("assigned_technician_id"),
            "assigned_slot": decision.get("assigned_slot"),
            "waitlist_promoted_id": decision.get("waitlist_promoted_id"),
            "alternatives_offered": decision.get("alternatives_offered", []),
            "human_handoff": bool(state.get("human_handoff")),
            "handoff_reason": state.get("handoff_reason"),
            "decision_reason": state.get("decision_reason") or decision.get("decision_reason", ""),
            "trace_id": state.get("trace_id"),
        }
    )


def build_voice_agent_graph(
    pg_repo: PostgresRepository,
    mongo_repo: MongoRepository,
    faq_kb: FAQKnowledgeBase,
    llm: BaseChatModel,
) -> CompiledStateGraph:
    """Assemble and compile the 3-agent + RAG + Human Handoff LangGraph workflow."""
    calling_agent = CallingAgent()
    detail_agent = DetailAgent(llm)
    decision_agent = DecisionAgent(pg_repo)

    def calling_node(state: AgentGraphState) -> dict[str, Any]:
        is_dnd = state.get("do_not_call")
        if is_dnd is None:
            is_dnd = pg_repo.get_visit_context(state["visit_id"]).get("do_not_call", False)
        if is_dnd:
            reply = "Outbound call blocked: customer is marked Do-Not-Call."
            reason = "Outbound call blocked at entry because customer is marked Do-Not-Call."
            messages = list(state.get("messages") or [])
            messages.append({"speaker": "system", "text": reply, "timestamp": _now_iso()})
            updates: dict[str, Any] = {
                "messages": messages,
                "call_outcome": "dnd_blocked",
                "agent_reply": reply,
                "human_handoff": False,
                "decision_reason": reason,
                "decision_result": {
                    "action": "DND_BLOCKED",
                    "final_status": "dnd_cancelled",
                    "human_handoff": False,
                    "decision_reason": reason,
                },
                "next_step": "end",
            }
            _persist_mongo_artifacts(mongo_repo, {**state, **updates})
            return updates

        updates = calling_agent.handle_turn(state)
        pg_repo.record_call_response(
            visit_id=state["visit_id"],
            customer_id=state["customer_id"],
            dtmf_key=state.get("dtmf_input"),
            response_type=updates["call_outcome"],
            attempt_number=int(updates.get("dtmf_retries") or state.get("dtmf_retries") or 0) + 1,
            agent_reply=updates["agent_reply"],
        )
        return updates

    def detail_node(state: AgentGraphState) -> dict[str, Any]:
        return detail_agent.handle_turn(state)

    def rag_node(state: AgentGraphState) -> dict[str, Any]:
        question = (state.get("user_utterance") or "").strip()
        rag_res = faq_kb.answer_question(
            question,
            appliance_type=state.get("appliance_type"),
            strict_error_mode=bool(state.get("strict_error_mode")),
        )
        messages = list(state.get("messages") or [])
        messages.append({"speaker": "agent", "text": rag_res.answer, "timestamp": _now_iso()})
        updates: dict[str, Any] = {
            "messages": messages,
            "rag_result": rag_res.model_dump(mode="json"),
            "agent_reply": rag_res.answer,
            "human_handoff": rag_res.requires_human_handoff,
            "next_step": "human_handoff" if rag_res.requires_human_handoff else "end",
        }
        if rag_res.requires_human_handoff:
            updates["handoff_reason"] = f"FAQ/Pricing RAG could not answer: '{question}'"
            updates["decision_reason"] = (
                "Customer asked a question outside the FAQ/price list; avoided guessing and passed to human agent."
            )
        else:
            reason = "Answered customer FAQ/pricing question from grounded knowledge base; awaiting slot confirmation."
            updates["decision_reason"] = reason
            updates["decision_result"] = {
                "action": "FAQ_ANSWERED",
                "final_status": "booked",
                "human_handoff": False,
                "decision_reason": reason,
            }
            _persist_mongo_artifacts(mongo_repo, {**state, **updates})
        return updates

    def decision_node(state: AgentGraphState) -> dict[str, Any]:
        decision = decision_agent.decide(state)
        reply = state.get("agent_reply") or decision.decision_reason
        if decision.alternatives_offered:
            reply = (
                f"Sorry, your requested slot is already full. Available open slots tomorrow: "
                f"{', '.join(decision.alternatives_offered)}."
            )
        updates: dict[str, Any] = {
            "decision_result": decision.model_dump(mode="json"),
            "decision_reason": decision.decision_reason,
            "human_handoff": decision.human_handoff,
            "handoff_reason": decision.handoff_reason or state.get("handoff_reason"),
            "agent_reply": reply,
            "next_step": "human_handoff" if decision.human_handoff else "end",
        }
        if not decision.human_handoff:
            merged_state = {**state, **updates}
            _persist_mongo_artifacts(mongo_repo, merged_state)
        return updates

    def human_handoff_node(state: AgentGraphState) -> dict[str, Any]:
        merged = dict(state)
        if not merged.get("decision_result"):
            decision = decision_agent.decide(merged)
            merged["decision_result"] = decision.model_dump(mode="json")
            merged["decision_reason"] = decision.decision_reason
            merged["handoff_reason"] = decision.handoff_reason or merged.get("handoff_reason")

        reason = merged.get("handoff_reason") or "Customer requires human coordinator assistance."
        messages = list(merged.get("messages") or [])
        handoff_note = f"[HUMAN HANDOFF] Visit {merged.get('visit_id')}: {reason}"
        messages.append({"speaker": "system", "text": handoff_note, "timestamp": _now_iso()})
        merged["messages"] = messages
        merged["human_handoff"] = True
        merged["handoff_reason"] = reason
        _persist_mongo_artifacts(mongo_repo, merged)
        return {
            "messages": messages,
            "decision_result": merged["decision_result"],
            "decision_reason": merged["decision_reason"],
            "human_handoff": True,
            "handoff_reason": reason,
        }

    def route_after_calling(state: AgentGraphState) -> str:
        step = state.get("next_step")
        if step == "end":
            return END
        if step == "detail":
            return "detail_node"
        if step == "human_handoff":
            return "human_handoff_node"
        return "decision_node"

    def route_after_detail(state: AgentGraphState) -> str:
        step = state.get("next_step")
        if step == "rag":
            return "rag_node"
        if step == "human_handoff":
            return "human_handoff_node"
        return "decision_node"

    def route_after_rag(state: AgentGraphState) -> str:
        step = state.get("next_step")
        if step == "human_handoff":
            return "human_handoff_node"
        if step == "end":
            return END
        return "decision_node"

    def route_after_decision(state: AgentGraphState) -> str:
        if state.get("next_step") == "human_handoff":
            return "human_handoff_node"
        return END

    builder = StateGraph(AgentGraphState)
    builder.add_node("calling_node", calling_node)
    builder.add_node("detail_node", detail_node)
    builder.add_node("rag_node", rag_node)
    builder.add_node("decision_node", decision_node)
    builder.add_node("human_handoff_node", human_handoff_node)

    builder.add_edge(START, "calling_node")
    builder.add_conditional_edges(
        "calling_node",
        route_after_calling,
        {
            "detail_node": "detail_node",
            "decision_node": "decision_node",
            "human_handoff_node": "human_handoff_node",
            END: END,
        },
    )
    builder.add_conditional_edges(
        "detail_node",
        route_after_detail,
        {
            "rag_node": "rag_node",
            "decision_node": "decision_node",
            "human_handoff_node": "human_handoff_node",
        },
    )
    builder.add_conditional_edges(
        "rag_node",
        route_after_rag,
        {
            "decision_node": "decision_node",
            "human_handoff_node": "human_handoff_node",
            END: END,
        },
    )
    builder.add_conditional_edges(
        "decision_node",
        route_after_decision,
        {
            "human_handoff_node": "human_handoff_node",
            END: END,
        },
    )
    builder.add_edge("human_handoff_node", END)
    return builder.compile()


def run_visit_workflow(
    graph: CompiledStateGraph,
    input_state: dict[str, Any],
    run_name: str | None = None,
) -> dict[str, Any]:
    """Execute the compiled LangGraph workflow for one customer call."""
    payload: dict[str, Any] = {
        "call_id": input_state.get("call_id") or f"CALL-{uuid4().hex[:8]}",
        "messages": list(input_state.get("messages") or []),
        "dtmf_retries": int(input_state.get("dtmf_retries") or 0),
        "human_handoff": False,
        **input_state,
    }
    config: dict[str, Any] = {}
    if run_name:
        config["run_name"] = run_name
    return graph.invoke(payload, config=config)
