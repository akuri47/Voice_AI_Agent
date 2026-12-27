# Shramii Voice AI Agent — System Design Specification

**Date:** 2026-12-28  
**Assignment:** Shramii AI/ML Intern Assignment — Voice AI Agent  
**Target Deadline:** 2026-12-28 ~19:00 IST  

---

## 1. Intent & Goals

Build a clean, modular, production-patterned **Voice AI Agent** for a home appliance repair company that calls customers with visits booked for tomorrow to confirm attendance, collect structured visit details (in English, Hindi, or Hinglish), answer FAQ/pricing questions via RAG, and compute tomorrow's final technician schedule without double-booking.

**Why this architecture:**
- Covers every requirement in the assignment brief cleanly so the entire codebase can be explained confidently in a **20-minute technical review**.
- Uses **real LangGraph, LangChain, RAG, LangSmith, PostgreSQL, and MongoDB**—with zero fragile workarounds—while separating deterministic scheduling/safety guards from LLM extraction so all **8 mandatory test cases** behave predictably.

### Non-Goals / Anti-Goals
- **No actual cold-calling or real customer PII:** Mock data only (10 visits, 3 technicians, 4 waitlisted customers).
- **No fine-tuning training job:** Provide 10 validated JSONL examples as specified.
- **No mandatory live PSTN telephony:** Text simulation (CLI + Streamlit web UI with optional speech input/transcription) fulfills the assignment's simulation allowance reliably within the 2-day deadline.
- **No silent price hallucination or double-booking:** Unknown prices must route to a human; overlapping technician slots must be blocked at both application and PostgreSQL constraint levels.

---

## 2. Technology Choices & Constraints

| Layer | Choice | Rationale |
|-------|--------|-----------|
| Runtime & Packaging | Python `3.12` via `uv` | `uv` (`0.11.2`) is installed locally; pinning `>=3.11,<3.13` avoids Python 3.14 binary wheel gaps in ML/DB packages. |
| Orchestration | `langgraph` (`StateGraph`) | Native typed state, conditional routing, human-handoff terminal state, and direct Mermaid graph export for the flow diagram. |
| LLM & Structured Output | `langchain` + `langchain-core` (`init_chat_model` / provider factory supporting OpenAI, Gemini, Groq) | Single `.env`-switched provider using `ChatPromptTemplate` and `.with_structured_output(ExtractedVisitDetails)`. |
| RAG | `InMemoryVectorStore` + provider embeddings (with deterministic keyword/BM25 fallback for offline tests) over `data/faq_and_pricing.md` | Zero native C-build friction; traces cleanly in LangSmith; prevents hallucinated answers via groundedness check. |
| Relational DB | **PostgreSQL 18** (`psycopg[binary]`) | Already installed and running locally (`postgresql-x64-18`). Enforces referential integrity and prevents double-booking via partial `UNIQUE` index. |
| Document DB | **MongoDB** (`pymongo`) | Stores variable-length call transcripts, multilingual extracted JSON, and decision audit logs. Can run via local MongoDB (`winget`) or MongoDB Atlas URI. |
| Tracing | **LangSmith** | Captures end-to-end LangGraph + RAG + LLM runs, exporting 1 successful trace and 1 intentional failed/error trace. |
| UI / Simulation | Interactive CLI (`scripts/run_cli.py`) + **Streamlit** (`app/streamlit_app.py`) | Supports interactive English/Hindi/Hinglish text, optional voice upload/microphone transcription, 8-case runner, and live DB viewers for the 3-min demo video. |

---

## 3. Data Architecture (PostgreSQL vs. MongoDB)

### Why Two Databases?
- **PostgreSQL (System of Record & Scheduling Integrity):** Customers, technicians, visits, waiting list, call outcomes, and the final schedule are highly relational and transactional. Booking a technician slot requires **ACID transactions** and a **database-enforced unique constraint** so two concurrent workflows cannot double-book the same `(technician_id, schedule_date, time_slot)`.
- **MongoDB (Conversational & Audit Store):** Full multi-turn call transcripts (mixing English/Hindi/Hinglish), evolving extracted JSON payloads with optional/extra fields, and step-by-step agent decision logs vary in schema per call outcome and are naturally document-oriented.

### PostgreSQL Schema (`db/schema.sql`)
1. `customers` (`customer_id` PK, `name`, `phone`, `preferred_language`, `address_line`, `landmark`, `do_not_call` BOOLEAN DEFAULT FALSE, `created_at`)
2. `technicians` (`technician_id` PK, `name`, `skills` TEXT[], `active` BOOLEAN DEFAULT TRUE)
3. `visits` (`visit_id` PK, `customer_id` FK, `appliance_type`, `problem_summary`, `visit_date`, `requested_slot`, `status` [`booked` | `confirmed` | `rescheduled` | `cancelled` | `unconfirmed` | `dnd_cancelled` | `human_handoff`], `assigned_technician_id` FK nullable)
4. `waiting_list` (`waitlist_id` PK, `customer_id` FK, `appliance_type`, `problem_summary`, `preferred_slot`, `priority_rank`, `status` [`waiting` | `assigned` | `expired`], `assigned_visit_id` FK nullable)
5. `call_responses` (`response_id` PK, `visit_id` FK, `customer_id` FK, `dtmf_key`, `response_type` [`confirmed` | `cancelled` | `reschedule` | `no_answer` | `wrong_key` | `dnd_opt_out`], `attempt_number`, `agent_reply`, `created_at`)
6. `final_schedule` (`schedule_id` PK, `visit_id` FK UNIQUE, `technician_id` FK, `schedule_date`, `time_slot`, `source` [`original_confirmed` | `rescheduled` | `waitlist_backfill`], `status` [`scheduled` | `cancelled`], `decision_reason`, `created_at`)
   - **Double-booking prevention:**
     ```sql
     CREATE UNIQUE INDEX uq_technician_slot_active
     ON final_schedule (technician_id, schedule_date, time_slot)
     WHERE status = 'scheduled';
     ```
   - **Required Demo SQL Query:** Lists tomorrow's schedule ordered by technician and time slot, showing customer, appliance, problem, slot source, and one-line decision reason.

### MongoDB Collections
1. `call_transcripts`: `{ call_id, visit_id, customer_id, channel, language, turns: [{speaker, text, dtmf, timestamp}], outcome, human_handoff, created_at }`
2. `extracted_details`: `{ call_id, visit_id, customer_id, raw_text, extracted_json, validation_status, created_at }`
3. `agent_decision_logs`: `{ call_id, visit_id, customer_id, action, assigned_technician_id, assigned_slot, waitlist_promoted_id, human_handoff, handoff_reason, decision_reason, trace_id, created_at }`
   - **Required Demo MongoDB Query:** `db.agent_decision_logs.find({ "human_handoff": true }).sort({ "created_at": -1 })`

---

## 4. LangGraph State Machine & Agent Responsibilities

### Shared Graph State (`AgentGraphState`)
Carries `call_id`, `visit_id`, `customer_id`, `customer_name`, `language`, `visit_date`, `current_slot`, `appliance_type`, `dtmf_input`, `dtmf_retries`, `user_utterance`, `messages` (conversation turns), `call_outcome`, `extracted_details` (`ExtractedVisitDetails | None`), `rag_result` (`RAGResult | None`), `decision_result` (`DecisionResult | None`), `agent_reply`, `human_handoff` (`bool`), `handoff_reason` (`str | None`), `decision_reason` (`str`), `next_step`.

### Node Flow & Conditional Routing
1. **`calling_node` (Calling Agent):**
   - Initiates with exact prompt: `"Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to reschedule."`
   - Evaluates `dtmf_input` (and checks early utterance for DND):
     - `1` -> saves `confirmed` -> routes to `detail_node`
     - `2` -> saves `cancelled` -> routes to `decision_node` (freed slot -> waitlist backfill)
     - `3` -> saves `reschedule` -> routes to `detail_node`
     - `no_answer` -> saves `no_answer` -> routes to `decision_node` (queue callback, no technician dispatched)
     - Invalid key (e.g. `7`) -> saves `wrong_key`, replies with valid-key guidance; retries up to 2 times, then routes to `decision_node` (`human_handoff=True` if still unresolved)
2. **`detail_node` (Detail Agent):**
   - Accepts free text or speech transcript in **English, Hindi, or Hinglish**.
   - Uses LangChain prompt + `.with_structured_output(ExtractedVisitDetails)` plus deterministic safety/DND guards.
   - Detects:
     - **DND opt-out** (`"Do not call me again"`, `"dobara call mat karna"`) -> sets `intent="dnd_opt_out"` -> routes to `decision_node`
     - **Urgent safety hazard** (burning smell, smoke, sparks, electric shock, gas leak) -> sets `is_urgent_safety=True` -> gives unplug safety advice -> routes to `human_handoff_node` / `decision_node`
     - **Contradiction after pressing 1** (`"Actually, I will not be home"`) -> overrides `call_outcome` to `cancelled` -> routes to `decision_node` (frees slot & backfills waitlist)
     - **Question / pricing inquiry** (`"How much will the repair cost?"`) -> routes to `rag_node`
     - **Vague / unclear slot or missing details** (`"Come sometime after lunch, maybe"`) -> marks `is_time_ambiguous=True` -> clarifies once if interactive or routes to `decision_node` (`human_handoff=True`)
     - **Complete details** -> saves `extracted_details` to MongoDB -> routes to `decision_node`
3. **`rag_node` (FAQ & Pricing RAG):**
   - Queries `data/faq_and_pricing.md` (covering visiting fee, specific listed job rates, service hours, 30-day warranty, cancellation policy).
   - Evaluates whether retrieved context contains a direct, certain answer for the exact question.
   - If answered confidently -> replies with grounded answer and continues detail/decision flow.
   - If **not found or requires inspection** (Case 7: `"How much will the repair cost?"`) -> explicitly says `"I don't know the exact repair cost without an inspection / it isn't in our fixed price list—passing you to a human agent."` and routes to `human_handoff_node`.
4. **`decision_node` (Decision Agent):**
   - Reads PostgreSQL availability across the **3 technicians** (`09:00-11:00`, `11:00-13:00`, `14:00-16:00`, `16:00-18:00`) and technician skills.
   - If `dnd_opt_out` -> marks customer `do_not_call=TRUE`, cancels visit, frees slot, promotes waitlist if slot opened, records 1-line reason.
   - If `cancelled` -> cancels visit, frees slot, promotes highest-priority skill-compatible customer from `waiting_list` into freed slot, records 1-line reason.
   - If `confirmed` or `reschedule` with clear slot -> checks skill-matched technician availability; if requested slot is **full** (Case 5), refuses double-booking, proposes open alternative slots (or places on waitlist/human callback), records 1-line reason; if open, books atomically via `book_slot_safe` (`UNIQUE` index protected).
   - If `no_answer`, `wrong_key` exhausted, `is_time_ambiguous`, `is_urgent_safety`, or RAG unknown -> marks `human_handoff=True`, records `handoff_reason` + 1-line `decision_reason`, routes to `human_handoff_node`.
5. **`human_handoff_node`:**
   - Formats structured handoff ticket (customer, visit, transcript summary, urgency, reason) and persists final transcript + extracted JSON + decision log to MongoDB and visit status `human_handoff` to PostgreSQL.

---

## 5. Coverage of All 8 Mandatory Test Cases

| # | Input / Scenario | Expected Flow & Output |
|---|---|---|
| 1 | Presses `7` | Calling agent saves `wrong_key` ("7"), explains valid keys (`1`, `2`, `3`), retries or escalates after max attempts with 1-line reason. |
| 2 | Does not answer | Calling agent saves `no_answer`, Decision agent marks `unconfirmed` & queues callback (prevents technician visiting locked home). |
| 3 | Presses `1`, then says `"Actually, I will not be home"` | Calling records `1`; Detail detects contradiction -> switches outcome to `cancelled`; Decision frees slot & assigns top compatible waitlist customer (`W1`) with 1-line reason. |
| 4 | Says `"Come sometime after lunch, maybe"` | Detail captures `raw_time_preference="after lunch, maybe"` and `is_time_ambiguous=True`; Decision routes to human handoff with 1-line reason. |
| 5 | Asks for a slot that is already full | Detail extracts full slot (`09:00-11:00`); Decision verifies 0 free technicians in PostgreSQL, blocks double-booking, offers open alternative slots (`14:00-16:00` / `16:00-18:00`) or waitlist, logs 1-line reason. |
| 6 | Reports a burning smell from the appliance | Detail flags `is_urgent_safety=True`, advises immediately unplugging appliance; Decision escalates immediately to `human_handoff` (`URGENT`) with 1-line reason. |
| 7 | Asks `"How much will the repair cost?"` (unknown) | Detail routes to `rag_node`; RAG finds no fixed total-repair-cost entry for un-diagnosed issue, states it does not know, and routes to `human_handoff` with 1-line reason. |
| 8 | Says `"Do not call me again"` | Guard detects DND opt-out; sets `customers.do_not_call=TRUE` in PostgreSQL, cancels automated follow-ups, frees slot (backfilling waitlist if applicable), logs 1-line reason. |

---

## 6. Deliverables & Integration Design

- **10 JSONL Samples (`data/finetuning_samples.jsonl`):** Chat-format fine-tuning examples covering English, Devanagari Hindi, and Hinglish inputs mapped to `ExtractedVisitDetails` JSON, validated automatically by pytest.
- **1-Page Integration Design (`docs/integration_design.md` + `docs/integration_design_onepager.html`):** Visual architecture + notes covering Booking Platform Trigger API, Telephony Webhooks (DTMF + Audio Stream + Status), LangGraph + RAG + LangSmith, PostgreSQL + MongoDB sync, CRM Handoff API, and Failure Handling (idempotency keys, DB lock conflict retries, LLM timeout fallback to human, DND compliance, DLQ).
- **Flow Diagram (`docs/flow_diagram.md`):** Mermaid state graph matching `workflow.py`.
- **LangSmith Traces (`docs/langsmith_traces.md`):** 1 successful end-to-end trace and 1 intentional failed/error trace.
- **Demo Script (`docs/demo_script.md`):** Exact 3-minute walkthrough covering PostgreSQL schema & tomorrow-by-technician SQL query, MongoDB saved doc & human-handoff query, all 8 test cases, RAG, and LangSmith traces.
