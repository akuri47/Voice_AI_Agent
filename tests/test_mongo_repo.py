from voice_agent.db.mongo import MongoRepository


class _FakeCollection:
    def __init__(self):
        self.docs = []
        self._seq = 0

    def delete_many(self, _filter):
        self.docs.clear()

    def insert_one(self, doc):
        self._seq += 1
        stored = {**doc, "_id": f"obj-{self._seq}"}
        self.docs.append(stored)

        class _Res:
            inserted_id = stored["_id"]

        return _Res()

    def find(self, query=None):
        query = query or {}
        matched = [
            d for d in self.docs
            if all(d.get(k) == v for k, v in query.items())
        ]

        class _Cursor(list):
            def sort(self, field, direction=-1):
                return _Cursor(
                    sorted(self, key=lambda x: str(x.get(field, "")), reverse=(direction < 0))
                )

        return _Cursor(matched)

    def find_one(self, query=None, sort=None):
        items = list(self.find(query))
        if sort and items:
            field, direction = sort[0]
            items.sort(key=lambda x: str(x.get(field, "")), reverse=(direction < 0))
        return items[0] if items else None


class _FakeMongoDB:
    def __init__(self):
        self.collections = {
            "call_transcripts": _FakeCollection(),
            "extracted_details": _FakeCollection(),
            "agent_decision_logs": _FakeCollection(),
        }

    def __getitem__(self, name):
        return self.collections.setdefault(name, _FakeCollection())


def test_save_and_query_human_handoff_cases():
    fake_db = _FakeMongoDB()
    repo = MongoRepository("mongodb://fake", "shramii_voice_agent", db=fake_db)

    id1 = repo.save_decision_log(
        {
            "call_id": "C-101",
            "visit_id": "V6",
            "customer_id": "CUST-6",
            "action": "ESCALATE",
            "human_handoff": True,
            "handoff_reason": "Burning smell reported",
            "decision_reason": "Urgent safety hazard escalated to human.",
        }
    )
    repo.save_decision_log(
        {
            "call_id": "C-102",
            "visit_id": "V1",
            "customer_id": "CUST-1",
            "action": "CONFIRM",
            "human_handoff": False,
            "decision_reason": "Customer confirmed 09:00-11:00 visit.",
        }
    )
    assert id1
    escalated = repo.get_human_handoff_cases()
    assert len(escalated) == 1
    assert escalated[0]["visit_id"] == "V6"
    assert escalated[0]["human_handoff"] is True


def test_save_transcript_and_get_sample_document():
    fake_db = _FakeMongoDB()
    repo = MongoRepository("mongodb://fake", "shramii_voice_agent", db=fake_db)
    repo.save_call_transcript(
        {
            "call_id": "C-101",
            "visit_id": "V1",
            "turns": [{"speaker": "agent", "text": "Press 1 to confirm..."}],
            "human_handoff": False,
        }
    )
    doc = repo.get_sample_document("call_transcripts")
    assert doc is not None
    assert doc["call_id"] == "C-101"
    repo.reset_collections()
    assert repo.get_sample_document("call_transcripts") is None
