from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pymongo import DESCENDING, MongoClient


class MongoRepository:
    """Document repository for call transcripts, extracted JSON, and decision audit logs."""

    COLLECTIONS = ("call_transcripts", "extracted_details", "agent_decision_logs")

    def __init__(
        self,
        mongodb_uri: str,
        db_name: str = "shramii_voice_agent",
        db: Any | None = None,
    ) -> None:
        self.mongodb_uri = mongodb_uri
        self.db_name = db_name
        self._client: MongoClient | None = None
        self._db = db

    @property
    def db(self) -> Any:
        if self._db is None:
            self._client = MongoClient(self.mongodb_uri, serverSelectionTimeoutMS=4000)
            self._db = self._client[self.db_name]
        return self._db

    def reset_collections(self) -> None:
        """Clear all assignment collections before a fresh demo or test suite run."""
        for col in self.COLLECTIONS:
            self.db[col].delete_many({})

    def _insert(self, collection_name: str, doc: dict[str, Any]) -> str:
        payload = dict(doc)
        payload.setdefault("created_at", datetime.now(UTC).isoformat())
        res = self.db[collection_name].insert_one(payload)
        return str(res.inserted_id)

    @staticmethod
    def _serialize(doc: dict[str, Any] | None) -> dict[str, Any] | None:
        if doc is None:
            return None
        out = dict(doc)
        if "_id" in out:
            out["_id"] = str(out["_id"])
        return out

    def save_call_transcript(self, doc: dict[str, Any]) -> str:
        """Save a multi-turn call transcript document."""
        return self._insert("call_transcripts", doc)

    def save_extracted_details(self, doc: dict[str, Any]) -> str:
        """Save raw text and structured JSON output from DetailAgent."""
        return self._insert("extracted_details", doc)

    def save_decision_log(self, doc: dict[str, Any]) -> str:
        """Save DecisionAgent action, reason, and human_handoff flag."""
        return self._insert("agent_decision_logs", doc)

    def get_sample_document(self, collection_name: str = "call_transcripts") -> dict[str, Any] | None:
        """Return the latest saved document from the specified collection."""
        if collection_name not in self.COLLECTIONS:
            raise ValueError(f"Unsupported collection: {collection_name}")
        doc = self.db[collection_name].find_one({}, sort=[("created_at", DESCENDING)])
        return self._serialize(doc)

    def get_human_handoff_cases(self) -> list[dict[str, Any]]:
        """Query all decision logs flagged for human handoff."""
        cursor = self.db["agent_decision_logs"].find({"human_handoff": True}).sort("created_at", DESCENDING)
        return [self._serialize(doc) for doc in cursor if doc is not None]
