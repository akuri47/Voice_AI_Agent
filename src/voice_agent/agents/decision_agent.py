from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from voice_agent.db.postgres import PostgresRepository
from voice_agent.schemas import AgentGraphState, CallResponseType, DecisionResult, SlotEnum


class DecisionAgent:
    """Builds tomorrow's technician schedule, backfills waitlist, and escalates urgent/unclear cases."""

    def __init__(self, pg_repo: PostgresRepository) -> None:
        self.pg_repo = pg_repo

    def decide(self, state: AgentGraphState) -> DecisionResult:
        """Compute scheduling/escalation action with a mandatory one-line reason."""
        visit_id = state["visit_id"]
        customer_id = state["customer_id"]
        details = state.get("extracted_details") or {}
        rag = state.get("rag_result") or {}
        outcome = state.get("call_outcome") or CallResponseType.NO_ANSWER.value

        ctx = self.pg_repo.get_visit_context(visit_id)
        appliance = state.get("appliance_type") or details.get("appliance_type") or ctx["appliance_type"]
        target_date = (
            date.fromisoformat(state["visit_date"])
            if state.get("visit_date")
            else date.today() + timedelta(days=1)
        )
        current_slot = state.get("current_slot") or ctx["current_slot"]
        assigned_tech = ctx.get("assigned_technician_id")

        # 1. Do-Not-Call Opt-Out (Case 8)
        if outcome == CallResponseType.DND_OPT_OUT.value:
            self.pg_repo.mark_customer_dnd(customer_id, visit_id)
            freed = self.pg_repo.free_visit_slot(visit_id, "Customer requested Do-Not-Call.")
            promoted = (
                self.pg_repo.promote_waitlist_for_freed_slot(
                    freed["technician_id"], freed["schedule_date"], freed["time_slot"], freed["skills"]
                )
                if freed
                else None
            )
            reason = "Customer opted out ('Do not call me again'); marked DND in PostgreSQL and cancelled visit"
            if promoted:
                reason += f", backfilling freed slot with {promoted['waitlist_id']}."
            else:
                reason += "."
            return DecisionResult(
                action="DND_OPT_OUT",
                final_status="dnd_cancelled",
                waitlist_promoted_id=promoted["waitlist_id"] if promoted else None,
                human_handoff=False,
                decision_reason=reason,
            )

        # 2. Urgent Safety Hazard (Case 6) or RAG Unknown (Case 7) or Explicit Human Handoff
        if details.get("is_urgent_safety") or rag.get("requires_human_handoff") or state.get("human_handoff"):
            self.pg_repo.update_visit_status(
                visit_id,
                "human_handoff",
                problem_summary=details.get("appliance_problem"),
                landmark=details.get("address_landmark"),
            )
            handoff_reason = state.get("handoff_reason") or (
                "Urgent appliance safety hazard reported."
                if details.get("is_urgent_safety")
                else "Question outside FAQ/pricing knowledge base."
                if rag.get("requires_human_handoff")
                else "Escalated to human coordinator."
            )
            decision_reason = state.get("decision_reason") or (
                f"{handoff_reason} Routed immediately to human handoff."
            )
            return DecisionResult(
                action="HUMAN_HANDOFF",
                final_status="human_handoff",
                human_handoff=True,
                handoff_reason=handoff_reason,
                decision_reason=decision_reason,
            )

        # 3. No Answer (Case 2)
        if outcome == CallResponseType.NO_ANSWER.value:
            self.pg_repo.update_visit_status(visit_id, "unconfirmed")
            return DecisionResult(
                action="UNCONFIRMED_CALLBACK",
                final_status="unconfirmed",
                human_handoff=True,
                handoff_reason="Customer did not answer confirmation call.",
                decision_reason="Customer did not answer; marked unconfirmed and queued callback before dispatching technician.",
            )

        # 4. Wrong Key (Case 1 single-turn prompt before max retries)
        if outcome == CallResponseType.WRONG_KEY.value:
            return DecisionResult(
                action="RETRY_DTMF",
                final_status="booked",
                human_handoff=False,
                decision_reason="Saved invalid keypad entry and prompted customer to press 1, 2, or 3.",
            )

        # 5. Cancelled Visit (DTMF 2 or Case 3 contradiction "Actually, I will not be home")
        if outcome == CallResponseType.CANCELLED.value:
            self.pg_repo.update_visit_status(visit_id, "cancelled")
            freed = self.pg_repo.free_visit_slot(visit_id, "Customer cancelled visit.")
            promoted = (
                self.pg_repo.promote_waitlist_for_freed_slot(
                    freed["technician_id"], freed["schedule_date"], freed["time_slot"], freed["skills"]
                )
                if freed
                else None
            )
            if promoted:
                reason = (
                    f"Visit cancelled; freed {freed['time_slot']} on {freed['technician_id']} "
                    f"filled from waitlist {promoted['waitlist_id']}."
                )
            else:
                reason = "Visit cancelled and slot freed; no compatible waiting list customer pending."
            return DecisionResult(
                action="CANCEL_AND_BACKFILL",
                final_status="cancelled",
                waitlist_promoted_id=promoted["waitlist_id"] if promoted else None,
                human_handoff=False,
                decision_reason=reason,
            )

        # 6. Unclear / Vague Time Preference (Case 4)
        if details.get("is_time_ambiguous") or details.get("intent") == "unclear":
            self.pg_repo.update_visit_status(
                visit_id,
                "human_handoff",
                problem_summary=details.get("appliance_problem"),
                landmark=details.get("address_landmark"),
            )
            raw_pref = details.get("raw_time_preference") or "unspecified timing"
            return DecisionResult(
                action="HUMAN_HANDOFF",
                final_status="human_handoff",
                human_handoff=True,
                handoff_reason=f"Vague time preference ({raw_pref}); needs human confirmation.",
                decision_reason=f"Preferred time ('{raw_pref}') is ambiguous; escalated to human coordinator.",
            )

        # 7. Confirmed or Reschedule with concrete slot
        requested_slot = details.get("preferred_time_slot") or current_slot
        problem_summary = details.get("appliance_problem")
        landmark = details.get("address_landmark")

        if outcome == CallResponseType.CONFIRMED.value and requested_slot == current_slot and assigned_tech:
            reason = f"Customer confirmed {requested_slot} visit; locked technician {assigned_tech} in final schedule."
            booked = self.pg_repo.book_slot_safe(
                visit_id=visit_id,
                technician_id=assigned_tech,
                schedule_date=target_date,
                time_slot=requested_slot,
                source="original_confirmed",
                decision_reason=reason,
            )
            if booked:
                self.pg_repo.update_visit_status(
                    visit_id,
                    "confirmed",
                    problem_summary=problem_summary,
                    landmark=landmark,
                )
                return DecisionResult(
                    action="CONFIRMED",
                    final_status="confirmed",
                    assigned_technician_id=assigned_tech,
                    assigned_slot=SlotEnum(requested_slot),
                    human_handoff=False,
                    decision_reason=reason,
                )

        # Reschedule or re-assign to requested_slot without double-booking
        available_techs = self.pg_repo.get_available_technicians(target_date, requested_slot, appliance)
        for tech in available_techs:
            tech_id = tech["technician_id"]
            reason = f"Assigned {tech_id} ({tech['name']}) to {requested_slot} for {appliance} visit."
            booked = self.pg_repo.book_slot_safe(
                visit_id=visit_id,
                technician_id=tech_id,
                schedule_date=target_date,
                time_slot=requested_slot,
                source="rescheduled",
                decision_reason=reason,
            )
            if booked:
                new_status = "rescheduled" if outcome == CallResponseType.RESCHEDULE.value or requested_slot != current_slot else "confirmed"
                self.pg_repo.update_visit_status(
                    visit_id,
                    new_status,
                    problem_summary=problem_summary,
                    landmark=landmark,
                    assigned_technician_id=tech_id,
                    requested_slot=requested_slot,
                )
                return DecisionResult(
                    action="RESCHEDULED" if new_status == "rescheduled" else "CONFIRMED",
                    final_status=new_status,
                    assigned_technician_id=tech_id,
                    assigned_slot=SlotEnum(requested_slot),
                    human_handoff=False,
                    decision_reason=reason,
                )

        # Requested slot is full across all skilled technicians (Case 5)
        open_options = self.pg_repo.find_open_slots(target_date, appliance)
        alternatives = [f"{opt['time_slot']} ({opt['technician_id']})" for opt in open_options]
        self.pg_repo.update_visit_status(
            visit_id,
            "human_handoff",
            problem_summary=problem_summary,
            landmark=landmark,
        )
        alt_text = ", ".join(alternatives) if alternatives else "no remaining slots tomorrow"
        return DecisionResult(
            action="SLOT_FULL_ALTERNATIVES",
            final_status="human_handoff",
            human_handoff=True,
            handoff_reason=f"Requested slot {requested_slot} is full across all skilled technicians.",
            decision_reason=f"Requested {requested_slot} is full; prevented double-booking and offered {alt_text}.",
            alternatives_offered=alternatives,
        )
