from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import psycopg

from voice_agent.db.mongo import MongoRepository
from voice_agent.db.postgres import PostgresRepository


class FakeCursor:
    def __init__(self, state: dict):
        self.state = state
        self._rows = []
        self._one = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, sql: str, params=None):
        q = " ".join(sql.split()).lower()
        params = params or ()
        self._rows = []
        self._one = None

        if q.startswith("insert into final_schedule"):
            visit_id, tech_id, sched_date, time_slot, source, reason = params
            for row in self.state["final_schedule"].values():
                if (
                    row["technician_id"] == tech_id
                    and row["schedule_date"] == sched_date
                    and row["time_slot"] == time_slot
                    and row["status"] == "scheduled"
                    and row["visit_id"] != visit_id
                ):
                    raise psycopg.errors.UniqueViolation(
                        "duplicate key value violates unique constraint uq_technician_slot_active"
                    )
            self.state["final_schedule"][visit_id] = {
                "visit_id": visit_id,
                "technician_id": tech_id,
                "schedule_date": sched_date,
                "time_slot": time_slot,
                "source": source,
                "status": "scheduled",
                "decision_reason": reason,
            }
        elif q.startswith("insert into call_responses"):
            visit_id, customer_id, dtmf_key, response_type, attempt_number, agent_reply = params
            idx = len(self.state["call_responses"]) + 1
            self.state["call_responses"][idx] = {
                "response_id": idx,
                "visit_id": visit_id,
                "customer_id": customer_id,
                "dtmf_key": dtmf_key,
                "response_type": response_type,
                "attempt_number": attempt_number,
                "agent_reply": agent_reply,
            }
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
        elif q.startswith("select count(*) from"):
            tbl = q.split("select count(*) from")[1].strip().split()[0]
            self._one = (len(self.state[tbl]),)
        elif "from visits v join customers c on v.customer_id = c.customer_id where v.visit_id = %s" in q:
            visit_id = params[0]
            v = self.state["visits"].get(visit_id)
            if v:
                c = self.state["customers"][v["customer_id"]]
                self._one = (
                    v["visit_id"],
                    v["customer_id"],
                    c["name"],
                    c["preferred_language"],
                    v["visit_date"],
                    v["requested_slot"],
                    v["appliance_type"],
                    v["problem_summary"],
                    v["status"],
                    v["assigned_technician_id"],
                    c["landmark"],
                    c["do_not_call"],
                )
        elif "from technicians" in q and "where active = true" in q:
            self._rows = [
                (t["technician_id"], t["name"], t["skills"])
                for t in sorted(self.state["technicians"].values(), key=lambda x: x["technician_id"])
            ]
        elif "select technician_id from final_schedule" in q:
            sched_date, time_slot = params
            self._rows = [
                (r["technician_id"],)
                for r in self.state["final_schedule"].values()
                if r["schedule_date"] == sched_date and r["time_slot"] == time_slot and r["status"] == "scheduled"
            ]
        elif "select fs.technician_id, fs.schedule_date, fs.time_slot, t.skills from final_schedule" in q:
            visit_id = params[0]
            row = self.state["final_schedule"].get(visit_id)
            if row and row["status"] == "scheduled":
                skills = self.state["technicians"][row["technician_id"]]["skills"]
                self._one = (row["technician_id"], row["schedule_date"], row["time_slot"], skills)
        elif "from waiting_list w" in q and "where w.status = 'waiting'" in q:
            require_non_dnd = "do_not_call = false" in q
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
                and (not require_non_dnd or not self.state["customers"][w["customer_id"]].get("do_not_call", False))
            ]
        elif q.startswith(("savepoint", "release savepoint", "rollback to savepoint")):
            pass
        elif "from final_schedule fs join technicians t" in q:
            target_date = params[0]
            rows = []
            for fs in self.state["final_schedule"].values():
                if fs["schedule_date"] == target_date and fs["status"] == "scheduled":
                    t = self.state["technicians"][fs["technician_id"]]
                    v = self.state["visits"][fs["visit_id"]]
                    c = self.state["customers"][v["customer_id"]]
                    rows.append(
                        (
                            t["technician_id"],
                            t["name"],
                            fs["schedule_date"],
                            fs["time_slot"],
                            v["visit_id"],
                            c["name"],
                            c["landmark"],
                            v["appliance_type"],
                            v["problem_summary"],
                            fs["source"],
                            fs["status"],
                            fs["decision_reason"],
                        )
                    )
            rows.sort(key=lambda r: (r[0], r[3]))
            self._rows = rows
        elif q.startswith("update final_schedule set status = 'cancelled'"):
            reason, visit_id = params
            if visit_id in self.state["final_schedule"]:
                self.state["final_schedule"][visit_id]["status"] = "cancelled"
                self.state["final_schedule"][visit_id]["decision_reason"] = reason
        elif q.startswith("update waiting_list set status = 'assigned'"):
            assigned_visit_id, waitlist_id = params
            self.state["waiting_list"][waitlist_id]["status"] = "assigned"
            self.state["waiting_list"][waitlist_id]["assigned_visit_id"] = assigned_visit_id
        elif q.startswith("update customers set do_not_call = true"):
            self.state["customers"][params[0]]["do_not_call"] = True
        elif q.startswith("update customers set landmark = %s"):
            landmark, visit_id = params
            cid = self.state["visits"][visit_id]["customer_id"]
            self.state["customers"][cid]["landmark"] = landmark
        elif q.startswith("update visits set status = 'dnd_cancelled'"):
            self.state["visits"][params[0]]["status"] = "dnd_cancelled"
        elif q.startswith("update visits set status = 'cancelled'"):
            self.state["visits"][params[0]]["status"] = "cancelled"
        elif q.startswith("update visits set status = %s"):
            status, problem, tech_id, slot, visit_id = params
            v = self.state["visits"][visit_id]
            v["status"] = status
            if problem is not None:
                v["problem_summary"] = problem
            if tech_id is not None:
                v["assigned_technician_id"] = tech_id
            if slot is not None:
                v["requested_slot"] = slot
        elif q.startswith("update visits set assigned_technician_id = %s"):
            tech_id, time_slot, visit_id = params
            if visit_id in self.state["visits"]:
                self.state["visits"][visit_id]["assigned_technician_id"] = tech_id
                self.state["visits"][visit_id]["requested_slot"] = time_slot

    def fetchall(self):
        return self._rows

    def fetchone(self):
        return self._one


class FakeConn:
    def __init__(self, state: dict):
        self.state = state

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def cursor(self):
        return FakeCursor(self.state)

    def commit(self):
        pass

    def rollback(self):
        pass


class FakeCollection:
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
        matched = [d for d in self.docs if all(d.get(k) == v for k, v in query.items())]

        class _Cursor(list):
            def sort(self, field, direction=-1):
                return _Cursor(sorted(self, key=lambda x: str(x.get(field, "")), reverse=(direction < 0)))

        return _Cursor(matched)

    def find_one(self, query=None, sort=None):
        items = list(self.find(query))
        if sort and items:
            field, direction = sort[0]
            items.sort(key=lambda x: str(x.get(field, "")), reverse=(direction < 0))
        return items[0] if items else None


class FakeMongoDB:
    def __init__(self):
        self.collections = {
            "call_transcripts": FakeCollection(),
            "extracted_details": FakeCollection(),
            "agent_decision_logs": FakeCollection(),
        }

    def __getitem__(self, name):
        return self.collections.setdefault(name, FakeCollection())


def create_seeded_repos():
    raw = json.loads(Path("data/mock_seed.json").read_text(encoding="utf-8"))
    tomorrow = date.today() + timedelta(days=1)
    state = {
        "technicians": {t["technician_id"]: t for t in raw["technicians"]},
        "customers": {c["customer_id"]: {**c, "do_not_call": False} for c in raw["customers"]},
        "visits": {v["visit_id"]: {**v, "visit_date": tomorrow, "status": "booked"} for v in raw["visits"]},
        "waiting_list": {w["waitlist_id"]: {**w, "status": "waiting", "assigned_visit_id": None} for w in raw["waiting_list"]},
        "final_schedule": {
            v["visit_id"]: {
                "visit_id": v["visit_id"],
                "technician_id": v["assigned_technician_id"],
                "schedule_date": tomorrow,
                "time_slot": v["requested_slot"],
                "source": "initial_booking",
                "status": "scheduled",
                "decision_reason": "Pre-booked slot pending customer confirmation call.",
            }
            for v in raw["visits"]
        },
        "call_responses": {},
    }
    pg_repo = PostgresRepository("postgresql://fake", connection_factory=lambda: FakeConn(state))
    mongo_repo = MongoRepository("mongodb://fake", "shramii_voice_agent", db=FakeMongoDB())
    return pg_repo, mongo_repo, state, tomorrow
