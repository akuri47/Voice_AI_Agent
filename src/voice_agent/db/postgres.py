from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import psycopg

from voice_agent.schemas import CallResponseType, SlotEnum

ALLOWED_TABLES = frozenset(
    {
        "customers",
        "technicians",
        "visits",
        "waiting_list",
        "call_responses",
        "final_schedule",
    }
)


class PostgresRepository:
    """Relational repository for bookings, technicians, waitlist, and double-booking-safe scheduling."""

    def __init__(
        self,
        database_url: str,
        connection_factory: Callable[[], Any] | None = None,
    ) -> None:
        self.database_url = database_url
        self._connection_factory = connection_factory

    @contextmanager
    def _connect(self) -> Any:
        conn = (
            self._connection_factory()
            if self._connection_factory is not None
            else psycopg.connect(self.database_url)
        )
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            close_fn = getattr(conn, "close", None)
            if callable(close_fn) and self._connection_factory is None:
                close_fn()

    def init_schema(self, schema_path: Path = Path("db/schema.sql")) -> None:
        """Create tables and double-booking unique index from DDL file."""
        ddl = schema_path.read_text(encoding="utf-8")
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(ddl)

    def seed_mock_data(
        self,
        seed_path: Path = Path("data/mock_seed.json"),
        schedule_date: date | None = None,
    ) -> None:
        """Reset and load the 10 visits, 3 technicians, and 4 waitlisted customers."""
        target_date = schedule_date or (date.today() + timedelta(days=1))
        data = json.loads(seed_path.read_text(encoding="utf-8"))

        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "TRUNCATE TABLE final_schedule, call_responses, waiting_list, visits, technicians, customers RESTART IDENTITY CASCADE"
                )
                for tech in data["technicians"]:
                    cur.execute(
                        """
                        INSERT INTO technicians (technician_id, name, skills, active)
                        VALUES (%s, %s, %s, TRUE)
                        """,
                        (tech["technician_id"], tech["name"], tech["skills"]),
                    )
                for cust in data["customers"]:
                    cur.execute(
                        """
                        INSERT INTO customers (customer_id, name, phone, preferred_language, address_line, landmark, do_not_call)
                        VALUES (%s, %s, %s, %s, %s, %s, FALSE)
                        """,
                        (
                            cust["customer_id"],
                            cust["name"],
                            cust["phone"],
                            cust["preferred_language"],
                            cust["address_line"],
                            cust["landmark"],
                        ),
                    )
                for visit in data["visits"]:
                    cur.execute(
                        """
                        INSERT INTO visits (
                            visit_id, customer_id, appliance_type, problem_summary,
                            visit_date, requested_slot, status, assigned_technician_id
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, 'booked', %s)
                        """,
                        (
                            visit["visit_id"],
                            visit["customer_id"],
                            visit["appliance_type"],
                            visit["problem_summary"],
                            target_date,
                            visit["requested_slot"],
                            visit["assigned_technician_id"],
                        ),
                    )
                    cur.execute(
                        """
                        INSERT INTO final_schedule (
                            visit_id, technician_id, schedule_date, time_slot, source, status, decision_reason
                        )
                        VALUES (%s, %s, %s, %s, 'initial_booking', 'scheduled', %s)
                        """,
                        (
                            visit["visit_id"],
                            visit["assigned_technician_id"],
                            target_date,
                            visit["requested_slot"],
                            "Pre-booked slot pending customer confirmation call.",
                        ),
                    )
                for wl in data["waiting_list"]:
                    cur.execute(
                        """
                        INSERT INTO waiting_list (
                            waitlist_id, customer_id, appliance_type, problem_summary,
                            preferred_slot, priority_rank, status, assigned_visit_id
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, 'waiting', NULL)
                        """,
                        (
                            wl["waitlist_id"],
                            wl["customer_id"],
                            wl["appliance_type"],
                            wl["problem_summary"],
                            wl["preferred_slot"],
                            wl["priority_rank"],
                        ),
                    )

    def count_rows(self, table_name: str) -> int:
        """Return row count for a whitelisted table."""
        if table_name not in ALLOWED_TABLES:
            raise ValueError(f"Unsupported table name: {table_name}")
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(f"SELECT COUNT(*) FROM {table_name}")
                row = cur.fetchone()
                return int(row[0]) if row else 0

    def get_visit_context(self, visit_id: str) -> dict[str, Any]:
        """Fetch visit + customer details needed to initialize a call workflow."""
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        v.visit_id, v.customer_id, c.name, c.preferred_language,
                        v.visit_date, v.requested_slot, v.appliance_type,
                        v.problem_summary, v.status, v.assigned_technician_id,
                        c.landmark, c.do_not_call
                    FROM visits v
                    JOIN customers c ON v.customer_id = c.customer_id
                    WHERE v.visit_id = %s
                    """,
                    (visit_id,),
                )
                row = cur.fetchone()
                if not row:
                    raise KeyError(f"Visit not found: {visit_id}")
                return {
                    "visit_id": row[0],
                    "customer_id": row[1],
                    "customer_name": row[2],
                    "language": row[3],
                    "visit_date": row[4].isoformat() if hasattr(row[4], "isoformat") else str(row[4]),
                    "current_slot": row[5],
                    "appliance_type": row[6],
                    "problem_summary": row[7],
                    "status": row[8],
                    "assigned_technician_id": row[9],
                    "landmark": row[10],
                    "do_not_call": bool(row[11]),
                }

    def record_call_response(
        self,
        visit_id: str,
        customer_id: str,
        dtmf_key: str | None,
        response_type: CallResponseType | str,
        attempt_number: int,
        agent_reply: str,
    ) -> None:
        """Persist every IVR / call outcome, including no_answer and wrong_key."""
        resp_val = response_type.value if isinstance(response_type, CallResponseType) else str(response_type)
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO call_responses (
                        visit_id, customer_id, dtmf_key, response_type, attempt_number, agent_reply
                    )
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (visit_id, customer_id, dtmf_key, resp_val, attempt_number, agent_reply),
                )

    def update_visit_status(
        self,
        visit_id: str,
        status: str,
        problem_summary: str | None = None,
        landmark: str | None = None,
        assigned_technician_id: str | None = None,
        requested_slot: str | None = None,
    ) -> None:
        """Update visit status and optional extracted details."""
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE visits
                    SET status = %s,
                        problem_summary = COALESCE(%s, problem_summary),
                        assigned_technician_id = COALESCE(%s, assigned_technician_id),
                        requested_slot = COALESCE(%s, requested_slot),
                        updated_at = NOW()
                    WHERE visit_id = %s
                    """,
                    (status, problem_summary, assigned_technician_id, requested_slot, visit_id),
                )
                if landmark:
                    cur.execute(
                        """
                        UPDATE customers
                        SET landmark = %s
                        WHERE customer_id = (SELECT customer_id FROM visits WHERE visit_id = %s)
                        """,
                        (landmark, visit_id),
                    )

    def mark_customer_dnd(self, customer_id: str, visit_id: str) -> None:
        """Flag customer as Do-Not-Call and cancel their active visit."""
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE customers SET do_not_call = TRUE WHERE customer_id = %s",
                    (customer_id,),
                )
                cur.execute(
                    "UPDATE visits SET status = 'dnd_cancelled', updated_at = NOW() WHERE visit_id = %s",
                    (visit_id,),
                )

    def get_available_technicians(
        self,
        schedule_date: date,
        time_slot: str,
        appliance_type: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return active technicians free in the target date+slot and skilled for the appliance."""
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT technician_id, name, skills FROM technicians WHERE active = TRUE ORDER BY technician_id"
                )
                techs = cur.fetchall()
                cur.execute(
                    """
                    SELECT technician_id FROM final_schedule
                    WHERE schedule_date = %s AND time_slot = %s AND status = 'scheduled'
                    """,
                    (schedule_date, time_slot),
                )
                busy_ids = {row[0] for row in cur.fetchall()}

        available: list[dict[str, Any]] = []
        for tech_id, name, skills in techs:
            if tech_id in busy_ids:
                continue
            skill_list = list(skills or [])
            if appliance_type and appliance_type not in skill_list:
                continue
            available.append({"technician_id": tech_id, "name": name, "skills": skill_list})
        return available

    def find_open_slots(
        self,
        schedule_date: date,
        appliance_type: str | None = None,
    ) -> list[dict[str, Any]]:
        """Find all open (slot, technician) pairs for the given date and appliance."""
        open_options: list[dict[str, Any]] = []
        for slot in SlotEnum:
            techs = self.get_available_technicians(schedule_date, slot.value, appliance_type)
            for tech in techs:
                open_options.append({"time_slot": slot.value, **tech})
        return open_options

    def book_slot_safe(
        self,
        visit_id: str,
        technician_id: str,
        schedule_date: date,
        time_slot: str,
        source: str,
        decision_reason: str,
    ) -> bool:
        """Atomically book or update a technician slot; return False if double-booked."""
        try:
            with self._connect() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO final_schedule (
                            visit_id, technician_id, schedule_date, time_slot, source, status, decision_reason
                        )
                        VALUES (%s, %s, %s, %s, %s, 'scheduled', %s)
                        ON CONFLICT (visit_id) DO UPDATE SET
                            technician_id = EXCLUDED.technician_id,
                            schedule_date = EXCLUDED.schedule_date,
                            time_slot = EXCLUDED.time_slot,
                            source = EXCLUDED.source,
                            status = 'scheduled',
                            decision_reason = EXCLUDED.decision_reason
                        """,
                        (visit_id, technician_id, schedule_date, time_slot, source, decision_reason),
                    )
                    cur.execute(
                        """
                        UPDATE visits
                        SET assigned_technician_id = %s,
                            requested_slot = %s,
                            updated_at = NOW()
                        WHERE visit_id = %s
                        """,
                        (technician_id, time_slot, visit_id),
                    )
            return True
        except psycopg.errors.UniqueViolation:
            return False

    def _free_slot_on_cursor(self, cur: Any, visit_id: str, reason: str) -> dict[str, Any] | None:
        cur.execute(
            """
            SELECT fs.technician_id, fs.schedule_date, fs.time_slot, t.skills
            FROM final_schedule fs
            JOIN technicians t ON fs.technician_id = t.technician_id
            WHERE fs.visit_id = %s AND fs.status = 'scheduled'
            """,
            (visit_id,),
        )
        row = cur.fetchone()
        if not row:
            return None
        tech_id, sched_date, time_slot, skills = row
        cur.execute(
            """
            UPDATE final_schedule
            SET status = 'cancelled', decision_reason = %s
            WHERE visit_id = %s
            """,
            (reason, visit_id),
        )
        return {
            "technician_id": tech_id,
            "schedule_date": sched_date,
            "time_slot": time_slot,
            "skills": list(skills or []),
        }

    def _promote_waitlist_on_cursor(
        self,
        cur: Any,
        technician_id: str,
        schedule_date: date,
        time_slot: str,
        tech_skills: list[str],
    ) -> dict[str, Any] | None:
        cur.execute(
            """
            SELECT
                w.waitlist_id, w.customer_id, c.name, w.appliance_type,
                w.problem_summary, w.preferred_slot, w.priority_rank
            FROM waiting_list w
            JOIN customers c ON w.customer_id = c.customer_id
            WHERE w.status = 'waiting'
              AND c.do_not_call = FALSE
            ORDER BY w.priority_rank ASC
            FOR UPDATE OF w SKIP LOCKED
            """
        )
        candidates = cur.fetchall()

        chosen = None
        for row in candidates:
            if row[3] in tech_skills:
                chosen = row
                break

        if chosen is None:
            return None

        waitlist_id, customer_id, customer_name, appliance, problem, _, rank = chosen
        promoted_visit_id = f"V-{waitlist_id}"
        reason = (
            f"Freed {time_slot} slot on {technician_id} filled from waiting list "
            f"{waitlist_id} ({customer_name}, rank {rank}, {appliance})."
        )
        try:
            cur.execute("SAVEPOINT sp_waitlist_promote")
            cur.execute(
                """
                INSERT INTO visits (
                    visit_id, customer_id, appliance_type, problem_summary,
                    visit_date, requested_slot, status, assigned_technician_id
                )
                VALUES (%s, %s, %s, %s, %s, %s, 'confirmed', %s)
                ON CONFLICT (visit_id) DO UPDATE SET
                    status = 'confirmed',
                    assigned_technician_id = EXCLUDED.assigned_technician_id,
                    requested_slot = EXCLUDED.requested_slot
                """,
                (promoted_visit_id, customer_id, appliance, problem, schedule_date, time_slot, technician_id),
            )
            cur.execute(
                """
                INSERT INTO final_schedule (
                    visit_id, technician_id, schedule_date, time_slot, source, status, decision_reason
                )
                VALUES (%s, %s, %s, %s, %s, 'scheduled', %s)
                ON CONFLICT (visit_id) DO UPDATE SET
                    technician_id = EXCLUDED.technician_id,
                    schedule_date = EXCLUDED.schedule_date,
                    time_slot = EXCLUDED.time_slot,
                    source = EXCLUDED.source,
                    status = 'scheduled',
                    decision_reason = EXCLUDED.decision_reason
                """,
                (promoted_visit_id, technician_id, schedule_date, time_slot, "waitlist_backfill", reason),
            )
            cur.execute(
                """
                UPDATE waiting_list
                SET status = 'assigned', assigned_visit_id = %s
                WHERE waitlist_id = %s
                """,
                (promoted_visit_id, waitlist_id),
            )
            cur.execute("RELEASE SAVEPOINT sp_waitlist_promote")
        except psycopg.errors.UniqueViolation:
            cur.execute("ROLLBACK TO SAVEPOINT sp_waitlist_promote")
            return None

        return {
            "waitlist_id": waitlist_id,
            "customer_id": customer_id,
            "customer_name": customer_name,
            "visit_id": promoted_visit_id,
            "appliance_type": appliance,
            "technician_id": technician_id,
            "time_slot": time_slot,
            "decision_reason": reason,
        }

    def free_visit_slot(self, visit_id: str, reason: str) -> dict[str, Any] | None:
        """Cancel an existing scheduled slot for a visit and return the freed slot details."""
        with self._connect() as conn:
            with conn.cursor() as cur:
                return self._free_slot_on_cursor(cur, visit_id, reason)

    def promote_waitlist_for_freed_slot(
        self,
        technician_id: str,
        schedule_date: date,
        time_slot: str,
        tech_skills: list[str],
    ) -> dict[str, Any] | None:
        """Assign the highest-priority skill-compatible non-DND waitlisted customer into a freed slot."""
        with self._connect() as conn:
            with conn.cursor() as cur:
                return self._promote_waitlist_on_cursor(cur, technician_id, schedule_date, time_slot, tech_skills)

    def cancel_or_dnd_and_backfill(
        self,
        visit_id: str,
        customer_id: str,
        is_dnd: bool,
        reason: str,
    ) -> dict[str, Any]:
        """Atomically mark cancel/DND, free the visit's slot, and backfill from waiting list."""
        with self._connect() as conn:
            with conn.cursor() as cur:
                if is_dnd:
                    cur.execute(
                        "UPDATE customers SET do_not_call = TRUE WHERE customer_id = %s",
                        (customer_id,),
                    )
                    cur.execute(
                        "UPDATE visits SET status = 'dnd_cancelled', updated_at = NOW() WHERE visit_id = %s",
                        (visit_id,),
                    )
                else:
                    cur.execute(
                        "UPDATE visits SET status = 'cancelled', updated_at = NOW() WHERE visit_id = %s",
                        (visit_id,),
                    )
                freed = self._free_slot_on_cursor(cur, visit_id, reason)
                promoted = (
                    self._promote_waitlist_on_cursor(
                        cur,
                        freed["technician_id"],
                        freed["schedule_date"],
                        freed["time_slot"],
                        freed["skills"],
                    )
                    if freed
                    else None
                )
                return {"freed": freed, "promoted": promoted}

    def get_tomorrow_schedule_by_technician(
        self,
        schedule_date: date | None = None,
    ) -> list[dict[str, Any]]:
        """Run the demo SQL query listing tomorrow's schedule ordered by technician and slot."""
        target_date = schedule_date or (date.today() + timedelta(days=1))
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        t.technician_id,
                        t.name AS technician_name,
                        fs.schedule_date,
                        fs.time_slot,
                        v.visit_id,
                        c.name AS customer_name,
                        c.landmark,
                        v.appliance_type,
                        v.problem_summary,
                        fs.source,
                        fs.status,
                        fs.decision_reason
                    FROM final_schedule fs
                    JOIN technicians t ON fs.technician_id = t.technician_id
                    JOIN visits v ON fs.visit_id = v.visit_id
                    JOIN customers c ON v.customer_id = c.customer_id
                    WHERE fs.schedule_date = %s
                      AND fs.status = 'scheduled'
                    ORDER BY t.technician_id, fs.time_slot
                    """,
                    (target_date,),
                )
                rows = cur.fetchall()
        return [
            {
                "technician_id": r[0],
                "technician_name": r[1],
                "schedule_date": r[2].isoformat() if hasattr(r[2], "isoformat") else str(r[2]),
                "time_slot": r[3],
                "visit_id": r[4],
                "customer_name": r[5],
                "landmark": r[6],
                "appliance_type": r[7],
                "problem_summary": r[8],
                "source": r[9],
                "status": r[10],
                "decision_reason": r[11],
            }
            for r in rows
        ]

    def get_all_visits_and_waitlist(self) -> dict[str, list[dict[str, Any]]]:
        """Return summary rows of visits and waiting list for CLI/Streamlit display."""
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT v.visit_id, c.name, v.appliance_type, v.requested_slot, v.status, v.assigned_technician_id, c.do_not_call
                    FROM visits v
                    JOIN customers c ON v.customer_id = c.customer_id
                    ORDER BY v.visit_id
                    """
                )
                visits = [
                    {
                        "visit_id": r[0],
                        "customer_name": r[1],
                        "appliance_type": r[2],
                        "requested_slot": r[3],
                        "status": r[4],
                        "assigned_technician_id": r[5],
                        "do_not_call": bool(r[6]),
                    }
                    for r in cur.fetchall()
                ]
                cur.execute(
                    """
                    SELECT w.waitlist_id, c.name, w.appliance_type, w.preferred_slot, w.priority_rank, w.status, w.assigned_visit_id
                    FROM waiting_list w
                    JOIN customers c ON w.customer_id = c.customer_id
                    ORDER BY w.priority_rank
                    """
                )
                waitlist = [
                    {
                        "waitlist_id": r[0],
                        "customer_name": r[1],
                        "appliance_type": r[2],
                        "preferred_slot": r[3],
                        "priority_rank": r[4],
                        "status": r[5],
                        "assigned_visit_id": r[6],
                    }
                    for r in cur.fetchall()
                ]
        return {"visits": visits, "waitlist": waitlist}
