from __future__ import annotations

from pathlib import Path

from voice_agent.agents.calling_agent import CALLING_PROMPT
from voice_agent.config import build_chat_model, build_embeddings, configure_langsmith, get_settings
from voice_agent.db import MongoRepository, PostgresRepository
from voice_agent.graph import build_voice_agent_graph, run_visit_workflow
from voice_agent.rag import FAQKnowledgeBase


def main() -> None:
    settings = get_settings()
    configure_langsmith(settings)

    pg_repo = PostgresRepository(settings.database_url)
    mongo_repo = MongoRepository(settings.mongodb_uri, settings.mongodb_db_name)
    llm = build_chat_model(settings)
    faq_kb = FAQKnowledgeBase(
        Path("data/faq_and_pricing.md"),
        embeddings=build_embeddings(settings),
        llm=llm,
    )
    graph = build_voice_agent_graph(pg_repo, mongo_repo, faq_kb, llm)

    print("=== Shramii Voice AI Agent (Interactive CLI) ===")
    data = pg_repo.get_all_visits_and_waitlist()
    for v in data["visits"]:
        print(f"  {v['visit_id']} | {v['customer_name']} | {v['appliance_type']} | {v['requested_slot']} | {v['status']}")

    visit_id = input("\nEnter Visit ID to call (e.g. V1): ").strip() or "V1"
    ctx = pg_repo.get_visit_context(visit_id)
    if ctx["do_not_call"]:
        print(f"Blocked: customer {ctx['customer_name']} is marked Do-Not-Call.")
        return

    print(f"\nCalling {ctx['customer_name']} ({ctx['appliance_type']}, {ctx['current_slot']})...")
    print(f"Agent: {CALLING_PROMPT}")

    dtmf_retries = 0
    while True:
        dtmf = input("Customer DTMF (1 / 2 / 3 / 7 / no_answer): ").strip()
        utterance = None
        if dtmf in {"1", "3"}:
            utterance = input("Customer reply (Hindi / Hinglish / English): ").strip()
        elif dtmf.lower() == "dnd":
            dtmf = ""
            utterance = "Do not call me again"

        out = run_visit_workflow(
            graph,
            {
                **ctx,
                "dtmf_input": dtmf,
                "dtmf_retries": dtmf_retries,
                "user_utterance": utterance,
            },
            run_name=f"cli-call-{visit_id}",
        )
        print(f"\nAgent: {out.get('agent_reply')}")
        print(f"Decision Reason: {out.get('decision_reason')}")
        print(f"Human Handoff: {out.get('human_handoff')}")
        if out.get("extracted_details"):
            print("Extracted JSON:", out["extracted_details"])

        if out.get("call_outcome") == "wrong_key" and not out.get("human_handoff"):
            dtmf_retries += 1
            again = input("Retry keypad entry? (y/n): ").strip().lower()
            if again == "y":
                continue
        break


if __name__ == "__main__":
    main()
