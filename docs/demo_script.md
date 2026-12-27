# 3-Minute Demo Video Script & Checklist

Use this timed walkthrough when recording your 3-minute demo video:

1. **0:00–0:35 — Architecture & Flow (`docs/flow_diagram.md` & `app/streamlit_app.py`)**
   - Briefly show the LangGraph flow (`calling_node` -> `detail_node` -> `rag_node` -> `decision_node` -> `human_handoff_node`).
   - Show `.env` / PostgreSQL 18 + MongoDB seeded with **10 visits, 3 technicians, and 4 waitlisted customers**.

2. **0:35–1:30 — Live Agent Flow & Multilingual Extraction (`streamlit_app.py` / `scripts/run_cli.py`)**
   - Demonstrate Calling Agent prompt: `"Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to reschedule."`
   - Run a **Hindi/Hinglish** reply (e.g. `"मेरी वाशिंग मशीन का पानी नहीं निकल रहा, राम मंदिर के पास, सुबह 11 से 1 बजे"`) and show structured JSON output (`ExtractedVisitDetails`).
   - Show **RAG** answering a known FAQ (`₹299` visiting fee) vs. refusing to guess on Case 7 (`"How much will the repair cost?"`) and routing to a human.

3. **1:30–2:15 — All 8 Required Test Cases (`scripts/run_test_cases.py` / `docs/test_case_results.md`)**
   - Walk quickly through the 8-case summary table:
     - Case 1 (`7`) saved as `wrong_key`
     - Case 2 (`no_answer`) marked `unconfirmed`
     - Case 3 (`1` + `"Actually, I will not be home"`) cancelled + waitlist promoted (`W1`)
     - Case 4 (`"Come sometime after lunch, maybe"`) flagged ambiguous -> human handoff
     - Case 5 (full `09:00-11:00` slot) blocked double-booking + offered open slots
     - Case 6 (`burning smell`) urgent unplug warning + human handoff
     - Case 7 (`"How much will the repair cost?"`) RAG unknown -> human handoff
     - Case 8 (`"Do not call me again"`) marked `do_not_call=TRUE`

4. **2:15–2:45 — PostgreSQL & MongoDB Verification**
   - **PostgreSQL:** Show `db/schema.sql` (`uq_technician_slot_active` partial unique index) and run the SQL query listing **tomorrow's schedule by technician**:
     ```sql
     SELECT t.technician_id, t.name, fs.time_slot, v.visit_id, c.name, v.appliance_type, fs.source, fs.decision_reason
     FROM final_schedule fs
     JOIN technicians t ON fs.technician_id = t.technician_id
     JOIN visits v ON fs.visit_id = v.visit_id
     JOIN customers c ON v.customer_id = c.customer_id
     WHERE fs.schedule_date = CURRENT_DATE + 1 AND fs.status = 'scheduled'
     ORDER BY t.technician_id, fs.time_slot;
     ```
   - **MongoDB:** Show one saved document (`db.call_transcripts.findOne()`) and the query finding cases sent to a human:
     ```javascript
     db.agent_decision_logs.find({ "human_handoff": true }).sort({ "created_at": -1 })
     ```

5. **2:45–3:00 — LangSmith Traces & 1-Page Integration Design**
   - Show the **successful trace** and the **failed trace** in LangSmith, then briefly display `docs/integration_design_onepager.html`.
