from __future__ import annotations

import json
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel

from voice_agent.db.mongo import MongoRepository
from voice_agent.db.postgres import PostgresRepository
from voice_agent.graph.workflow import build_voice_agent_graph, run_visit_workflow
from voice_agent.rag.faq_retriever import FAQKnowledgeBase

EIGHT_TEST_CASES: list[dict[str, Any]] = [
    {
        "case_number": 1,
        "title": "Presses 7 (Wrong Key)",
        "visit_id": "V9",
        "dtmf_input": "7",
        "user_utterance": None,
        "expected": "Saves wrong_key ('7') and re-prompts valid options 1, 2, or 3.",
    },
    {
        "case_number": 2,
        "title": "Does not answer",
        "visit_id": "V2",
        "dtmf_input": "no_answer",
        "user_utterance": None,
        "expected": "Saves no_answer, marks visit unconfirmed, and queues human callback.",
    },
    {
        "case_number": 3,
        "title": "Presses 1, then says 'Actually, I will not be home'",
        "visit_id": "V1",
        "dtmf_input": "1",
        "user_utterance": "Actually, I will not be home",
        "expected": "Detects contradiction, cancels visit, frees slot, and backfills from waiting list.",
    },
    {
        "case_number": 4,
        "title": "Says 'Come sometime after lunch, maybe'",
        "visit_id": "V4",
        "dtmf_input": "3",
        "user_utterance": "Come sometime after lunch, maybe",
        "expected": "Flags ambiguous time preference and escalates to human with one-line reason.",
    },
    {
        "case_number": 5,
        "title": "Asks for a slot that is already full",
        "visit_id": "V7",
        "dtmf_input": "3",
        "user_utterance": "Refrigerator door seal loose, opposite TDI Mall, reschedule to 9 to 11 AM.",
        "expected": "Prevents double-booking in full 09:00-11:00 slot and offers open alternatives.",
    },
    {
        "case_number": 6,
        "title": "Reports a burning smell from the appliance",
        "visit_id": "V5",
        "dtmf_input": "1",
        "user_utterance": "There is a burning smell coming from my microwave near Apollo Pharmacy.",
        "expected": "Gives urgent unplug safety warning and escalates immediately to human handoff.",
    },
    {
        "case_number": 7,
        "title": "Asks 'How much will the repair cost?' (unknown)",
        "visit_id": "V8",
        "dtmf_input": "1",
        "user_utterance": "How much will the repair cost?",
        "expected": "RAG finds no fixed total cost, states uncertainty, and hands off to human.",
    },
    {
        "case_number": 8,
        "title": "Says 'Do not call me again'",
        "visit_id": "V10",
        "dtmf_input": "1",
        "user_utterance": "Do not call me again",
        "expected": "Marks customer do_not_call=TRUE in PostgreSQL, cancels visit, and frees slot.",
    },
]


def run_all_8_test_cases(
    pg_repo: PostgresRepository,
    mongo_repo: MongoRepository,
    faq_kb: FAQKnowledgeBase,
    llm: BaseChatModel,
) -> list[dict[str, Any]]:
    """Execute all 8 mandatory test cases sequentially through the compiled LangGraph workflow."""
    graph = build_voice_agent_graph(pg_repo, mongo_repo, faq_kb, llm)
    results: list[dict[str, Any]] = []

    for case in EIGHT_TEST_CASES:
        ctx = pg_repo.get_visit_context(case["visit_id"])
        output = run_visit_workflow(
            graph,
            {
                **ctx,
                "call_id": f"TEST-CASE-{case['case_number']}",
                "dtmf_input": case["dtmf_input"],
                "user_utterance": case["user_utterance"],
            },
            run_name=f"shramii-test-case-{case['case_number']}",
        )
        results.append(
            {
                "case_number": case["case_number"],
                "title": case["title"],
                "expected": case["expected"],
                "visit_id": case["visit_id"],
                "customer_id": ctx["customer_id"],
                "dtmf_input": case["dtmf_input"],
                "user_utterance": case["user_utterance"],
                "call_outcome": output.get("call_outcome"),
                "agent_reply": output.get("agent_reply"),
                "extracted_details": output.get("extracted_details"),
                "rag_result": output.get("rag_result"),
                "decision_result": output.get("decision_result"),
                "decision_reason": output.get("decision_reason"),
                "human_handoff": output.get("human_handoff"),
                "handoff_reason": output.get("handoff_reason"),
            }
        )
    return results


def format_test_case_report(
    results: list[dict[str, Any]],
    tomorrow_schedule: list[dict[str, Any]],
    human_handoff_docs: list[dict[str, Any]],
    sample_mongo_doc: dict[str, Any] | None,
) -> str:
    """Format the 8 test case runs and database query outputs into a Markdown report."""
    lines = [
        "# Shramii Voice AI Agent — 8 Test Case Execution Results",
        "",
        "## Test Case Matrix",
        "",
        "| Case | Behaviour | Visit | Outcome | Human Handoff | One-Line Decision Reason |",
        "|---|---|---|---|---|---|",
    ]
    for r in results:
        lines.append(
            f"| Case {r['case_number']} | {r['title']} | `{r['visit_id']}` | `{r['call_outcome']}` | "
            f"`{r['human_handoff']}` | {r.get('decision_reason') or '-'} |"
        )

    lines.extend(["", "## Detailed Per-Case Outputs", ""])
    for r in results:
        lines.extend(
            [
                f"### Case {r['case_number']}: {r['title']}",
                f"- **Visit:** `{r['visit_id']}` (`{r['customer_id']}`)",
                f"- **DTMF:** `{r['dtmf_input']}` | **Utterance:** `{r['user_utterance']}`",
                f"- **Agent Reply:** {r['agent_reply']}",
                f"- **Decision Reason:** {r.get('decision_reason')}",
                f"- **Human Handoff:** `{r['human_handoff']}` ({r.get('handoff_reason') or 'N/A'})",
                "",
            ]
        )

    lines.extend(
        [
            "## PostgreSQL — Tomorrow's Schedule by Technician",
            "",
            "| Technician | Slot | Visit | Customer | Appliance | Source | Decision Reason |",
            "|---|---|---|---|---|---|---|",
        ]
    )
    for row in tomorrow_schedule:
        lines.append(
            f"| {row['technician_id']} ({row['technician_name']}) | `{row['time_slot']}` | `{row['visit_id']}` | "
            f"{row['customer_name']} | {row['appliance_type']} | `{row['source']}` | {row['decision_reason']} |"
        )

    lines.extend(["", "## MongoDB — Sample Saved Transcript Document", "", "```json"])
    lines.append(json.dumps(sample_mongo_doc or {}, indent=2, default=str))
    lines.extend(["```", "", f"## MongoDB — Cases Sent to Human ({len(human_handoff_docs)} documents)", "", "```json"])
    lines.append(json.dumps(human_handoff_docs, indent=2, default=str))
    lines.append("```")
    return "\n".join(lines)
