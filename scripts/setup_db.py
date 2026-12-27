from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from voice_agent.config import get_settings
from voice_agent.db import MongoRepository, PostgresRepository


def setup_databases() -> None:
    """Initialize PostgreSQL schema, seed mock data, and reset MongoDB collections."""
    settings = get_settings()
    tomorrow = date.today() + timedelta(days=1)

    pg_repo = PostgresRepository(settings.database_url)
    pg_repo.init_schema(Path("db/schema.sql"))
    pg_repo.seed_mock_data(Path("data/mock_seed.json"), schedule_date=tomorrow)

    mongo_repo = MongoRepository(settings.mongodb_uri, settings.mongodb_db_name)
    mongo_repo.reset_collections()

    print(
        f"Database setup complete for {tomorrow.isoformat()}: "
        f"{pg_repo.count_rows('visits')} visits, "
        f"{pg_repo.count_rows('technicians')} technicians, "
        f"{pg_repo.count_rows('waiting_list')} waitlisted customers."
    )


if __name__ == "__main__":
    setup_databases()
