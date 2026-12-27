from datetime import date, timedelta
from pathlib import Path

import psycopg
import pytest

from voice_agent.db.postgres import PostgresRepository


class _FakeCursor:
    def __init__(self, state):
        self.state = state
        self._rows = []
        self._one = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, sql, params=None):
        q = " ".join(sql.split()).lower()
        params = params or ()
        if q.startswith("insert into final_schedule"):
            visit_id, tech_id, sched_date, time_slot, source, reason = params
            status = "scheduled"
            for row in self.state["final_schedule"].values():
                if (
                    row["technician_id"] == tech_id
                    and row["schedule_date"] == sched_date
                    and row["time_slot"] == time_slot
                    and row["status"] == "scheduled"
                    and row["visit_id"] != visit_id
                ):
                    raise psycopg.errors.UniqueViolation("duplicate key value violates unique constraint uq_technician_slot_active")
            self.state["final_schedule"][visit_id] = {
                "visit_id": visit_id,
                "technician_id": tech_id,
                "schedule_date": sched_date,
                "time_slot": time_slot,
                "source": source,
                "status": status,
                "decision_reason": reason,
            }
            self._rows = []
            self._one = None
        elif q.startswith("select fs.technician_id, fs.schedule_date, fs.time_slot, t.skills from final_schedule"):
            visit_id = params[0]
            row = self.state["final_schedule"].get(visit_id)
            if row and row["status"] == "scheduled":
                skills = self.state["technicians"][row["technician_id"]]["skills"]
                self._one = (row["technician_id"], row["schedule_date"], row["time_slot"], skills)
            else:
                self._one = None
        elif q.startswith("update final_schedule set status = 'cancelled'"):
            reason, visit_id = params
            if visit_id in self.state["final_schedule"]:
                self.state["final_schedule"][visit_id]["status"] = "cancelled"
                self.state["final_schedule"][visit_id]["decision_reason"] = reason
        elif q.startswith("insert into visits"):
            visit_id, customer_id, appliance, problem, sched_date, time_slot, tech_id = params
            self.state["visits"][visit_id] = {
                "visit_id": visit_id,
                "customer_id": customer_id,
                "appliance_type": appliance,
                "problem_summary": problem,
                "visit_date": sched_date,
                "requested_slot": time_slot,
                "status": "confirmed",
                "assigned_technician_id": tech_id,
            }
        elif q.startswith("update waiting_list set status = 'assigned'"):
            assigned_visit_id, waitlist_id = params
            self.state["waiting_list"][waitlist_id]["status"] = "assigned"
            self.state["waiting_list"][waitlist_id]["assigned_visit_id"] = assigned_visit_id
        elif q.startswith("update visits"):
            # Handle book_slot_safe's secondary update
            if len(params) == 3:
                tech_id, time_slot, visit_id = params
                if visit_id in self.state["visits"]:
                    self.state["visits"][visit_id]["assigned_technician_id"] = tech_id
                    self.state["visits"][visit_id]["requested_slot"] = time_slot
        elif q.startswith("select count(*) from"):
            tbl = q.split("select count(*) from")[1].strip().split()[0]
            self._one = (len(self.state[tbl]),)
        elif "from technicians" in q and "where active = true" in q:
            self._rows = [
                (t["technician_id"], t["name"], t["skills"])
                for t in self.state["technicians"].values()
            ]
        elif "select technician_id from final_schedule" in q:
            sched_date, time_slot = params
            self._rows = [
                (r["technician_id"],)
                for r in self.state["final_schedule"].values()
                if r["schedule_date"] == sched_date and r["time_slot"] == time_slot and r["status"] == "scheduled"
            ]
        elif "from waiting_list w" in q and "where w.status = 'waiting'" in q:
            self._rows = [
                (
                    w["waitlist_id"],
                    w["customer_id"],
                    self.state["customers"][w["customer_id"]]["name"],
                    w["appliance_type"],
                    w["problem_summary"],
                    w["preferred_slot"],
                    w["priority_rank"],
                )
                for w in sorted(self.state["waiting_list"].values(), key=lambda x: x["priority_rank"])
                if w["status"] == "waiting"
            ]
        else:
            self._rows = []
            self._one = None

    def fetchall(self):
        return self._rows

    def fetchone(self):
        return self._one


class _FakeConn:
    def __init__(self, state):
        self.state = state

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def cursor(self):
        return _FakeCursor(self.state)

    def commit(self):
        pass

    def rollback(self):
        pass


def _seeded_repo():
    import json

    raw = json.loads(Path("data/mock_seed.json").read_text(encoding="utf-8"))
    tomorrow = date.today() + timedelta(days=1)
    state = {
        "technicians": {t["technician_id"]: t for t in raw["technicians"]},
        "customers": {c["customer_id"]: {**c, "do_not_call": False} for c in raw["customers"]},
        "visits": {
            v["visit_id"]: {**v, "visit_date": tomorrow, "status": "booked"}
            for v in raw["visits"]
        },
        "waiting_list": {w["waitlist_id"]: {**w, "status": "waiting"} for w in raw["waiting_list"]},
        "final_schedule": {
            v["visit_id"]: {
                "visit_id": v["visit_id"],
                "technician_id": v["assigned_technician_id"],
                "schedule_date": tomorrow,
                "time_slot": v["requested_slot"],
                "source": "initial_booking",
                "status": "scheduled",
                "decision_reason": "Initial booking.",
            }
            for v in raw["visits"]
        },
        "call_responses": {},
    }
    repo = PostgresRepository("postgresql://fake", connection_factory=lambda: _FakeConn(state))
    return repo, state, tomorrow


def test_schema_sql_defines_six_tables_and_double_booking_unique_index():
    sql = Path("db/schema.sql").read_text(encoding="utf-8")
    for table in ("customers", "technicians", "visits", "waiting_list", "call_responses", "final_schedule"):
        assert f"CREATE TABLE IF NOT EXISTS {table}" in sql
    assert "CREATE UNIQUE INDEX IF NOT EXISTS uq_technician_slot_active" in sql
    assert "ON final_schedule (technician_id, schedule_date, time_slot)" in sql


def test_mock_seed_has_exact_counts():
    repo, _, _ = _seeded_repo()
    assert repo.count_rows("visits") == 10
    assert repo.count_rows("technicians") == 3
    assert repo.count_rows("waiting_list") == 4


def test_double_booking_prevented_at_db_level():
    repo, _, tomorrow = _seeded_repo()
    # T1 is already scheduled in 09:00-11:00 for tomorrow (visit V1)
    booked = repo.book_slot_safe(
        visit_id="V99",
        technician_id="T1",
        schedule_date=tomorrow,
        time_slot="09:00-11:00",
        source="rescheduled",
        decision_reason="Attempted duplicate slot",
    )
    assert booked is False


def test_get_available_technicians_for_full_vs_open_slot():
    repo, _, tomorrow = _seeded_repo()
    assert repo.get_available_technicians(tomorrow, "09:00-11:00", "AC") == []
    open_for_ac = repo.get_available_technicians(tomorrow, "14:00-16:00", "AC")
    assert [t["technician_id"] for t in open_for_ac] == ["T3"]


def test_waitlist_backfill_respects_technician_skills():
    repo, state, _ = _seeded_repo()
    # V2 is assigned to T2 (Washing Machine, Microwave). W1 wants AC so W1 must be skipped in favor of W2.
    freed = repo.free_visit_slot("V2", "Customer cancelled visit.")
    assert freed is not None
    promoted = repo.promote_waitlist_for_freed_slot(
        freed["technician_id"],
        freed["schedule_date"],
        freed["time_slot"],
        freed["skills"],
    )
    assert promoted is not None
    assert promoted["waitlist_id"] == "W2"
    assert state["waiting_list"]["W1"]["status"] == "waiting"
    assert state["waiting_list"]["W2"]["status"] == "assigned"
