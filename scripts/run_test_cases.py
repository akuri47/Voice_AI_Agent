from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from langchain_core.tracers.langchain import wait_for_all_tracers

from voice_agent.config import build_chat_model, build_embeddings, configure_langsmith, get_settings
from voice_agent.db import MongoRepository, PostgresRepository
from voice_agent.rag import FAQKnowledgeBase
from voice_agent.scenarios import format_test_case_report, run_all_8_test_cases


def main() -> None:
    settings = get_settings()
    configure_langsmith(settings)
    tomorrow = date.today() + timedelta(days=1)

    pg_repo = PostgresRepository(settings.database_url)
    pg_repo.init_schema(Path("db/schema.sql"))
    pg_repo.seed_mock_data(Path("data/mock_seed.json"), schedule_date=tomorrow)

    mongo_repo = MongoRepository(settings.mongodb_uri, settings.mongodb_db_name)
    mongo_repo.reset_collections()

    llm = build_chat_model(settings)
    faq_kb = FAQKnowledgeBase(
        Path("data/faq_and_pricing.md"),
        embeddings=build_embeddings(settings),
        llm=llm,
    )

    results = run_all_8_test_cases(pg_repo, mongo_repo, faq_kb, llm)
    schedule = pg_repo.get_tomorrow_schedule_by_technician(tomorrow)
    handoffs = mongo_repo.get_human_handoff_cases()
    sample_doc = mongo_repo.get_sample_document("call_transcripts")

    report = format_test_case_report(results, schedule, handoffs, sample_doc)
    out_path = Path("docs/test_case_results.md")
    out_path.write_text(report, encoding="utf-8")
    wait_for_all_tracers()
    print(f"Executed all 8 test cases and wrote report to {out_path}")


if __name__ == "__main__":
    main()
