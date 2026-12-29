from __future__ import annotations

from pathlib import Path

from langchain_core.tracers.langchain import wait_for_all_tracers

from voice_agent.config import build_chat_model, configure_langsmith, get_settings
from voice_agent.db import MongoRepository, PostgresRepository
from voice_agent.graph import build_voice_agent_graph, run_visit_workflow
from voice_agent.rag import FAQKnowledgeBase


def main() -> None:
    """Trigger an intentional failed LangGraph run so LangSmith captures a red Error trace."""
    settings = get_settings()
    configure_langsmith(settings)

    pg_repo = PostgresRepository(settings.database_url)
    mongo_repo = MongoRepository(settings.mongodb_uri, settings.mongodb_db_name)
    failing_llm = build_chat_model(settings, force_error=True)
    faq_kb = FAQKnowledgeBase(Path("data/faq_and_pricing.md"))
    graph = build_voice_agent_graph(pg_repo, mongo_repo, faq_kb, failing_llm)

    ctx = pg_repo.get_visit_context("V4")
    print("Running intentional strict-mode LLM failure to generate LangSmith Error trace...")
    try:
        run_visit_workflow(
            graph,
            {
                **ctx,
                "call_id": "LANGSMITH-FAILED-TRACE-DEMO",
                "dtmf_input": "1",
                "user_utterance": "Water dripping from indoor unit, behind Cool Joint, 11 to 1",
                "strict_error_mode": True,
            },
            run_name="shramii-failed-trace-demo",
        )
    except Exception as exc:
        print(f"Captured expected failed trace in LangSmith ({type(exc).__name__}: {exc})")
    finally:
        wait_for_all_tracers()


if __name__ == "__main__":
    main()
