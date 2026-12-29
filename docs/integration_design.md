# Integration Design — Plugging Voice AI Agent into an Existing Booking Platform (1-Page Overview)

```mermaid
flowchart LR
    BP["Existing Booking Platform<br/>(Scheduler & CRM)"] -->|"1. POST /api/v1/campaigns/confirmations<br/>(T-24h batch of tomorrow visits)"| GW["FastAPI Integration Gateway<br/>(Auth + Idempotency + Queue)"]
    GW -->|"2. Trigger Outbound Call"| TEL["Telephony Provider<br/>(Twilio / Exotel)"]
    TEL -->|"3. Signed Webhooks:<br/>/webhooks/telephony/dtmf<br/>/webhooks/telephony/speech-turn<br/>/webhooks/telephony/status"| GW
    GW -->|"4. Invoke Graph"| LG["LangGraph Orchestrator<br/>(Calling -> Detail -> RAG -> Decision)"]
    LG <-->|"Grounded FAQ/Pricing"| RAG["Vector Store<br/>(FAQ & Price List)"]
    LG -->|"Traces & Alerts"| LS["LangSmith Observability"]
    LG <-->|"Transactional Lock & Schedule"| PG[("PostgreSQL<br/>customers, visits, technicians,<br/>waiting_list, call_responses,<br/>final_schedule")]
    LG -->|"Transcripts, JSON & Logs"| MG[("MongoDB<br/>call_transcripts, extracted_details,<br/>agent_decision_logs")]
    GW -->|"5a. POST /booking-platform/schedule-updates<br/>(Confirmed / Rescheduled / Backfilled)"| BP
    GW -->|"5b. POST /crm/handoff-tickets<br/>(Urgent / Unclear / Unknown Cost)"| CRM["Human Operations Queue / CRM"]
```

## 1. APIs (Platform <-> Voice AI Gateway)
- **`POST /api/v1/campaigns/confirmations`** *(Inbound from Booking Platform)*: Receives tomorrow's visits (`visit_id`, `customer_id`, `phone`, `appliance_type`, `slot`, `do_not_call`) 24 hours prior; filters out `do_not_call=true` numbers before dialing.
- **`POST /booking-platform/schedule-updates`** *(Outbound Sync)*: Pushes final confirmed, cancelled, rescheduled, and waitlist-promoted slots back to the main booking platform using `visit_id` + `version` for optimistic concurrency.
- **`POST /crm/handoff-tickets`** *(Outbound Escalation)*: Opens priority tickets for urgent safety cases (burning smell), vague time slots, full-slot alternatives, or unknown RAG pricing questions.

## 2. Webhooks (Telephony Gateway -> Agent Service)
- **`POST /webhooks/telephony/dtmf`**: Receives keypad digits (`1`, `2`, `3`, `7`) and invokes `calling_node`. Returns TwiML/Exotel play/gather instructions.
- **`POST /webhooks/telephony/speech-turn`**: Streams speech-to-text transcript (Hindi/English) to `detail_node` + `rag_node` + `decision_node`.
- **`POST /webhooks/telephony/status`**: Captures `no_answer`, `busy`, `failed`, and `completed` events so unanswered calls are saved (`call_responses`) and queued for callback instead of sending technicians to locked homes.
- **Security & Idempotency**: Every webhook verifies `X-Twilio-Signature` / provider HMAC and deduplicates retries via `Idempotency-Key: <call_sid>:<turn_seq>` stored in Redis/PostgreSQL.

## 3. Database Tables & Dual-Store Sync
- **PostgreSQL (ACID System of Record):** `customers` (`do_not_call`), `technicians` (`skills[]`), `visits`, `waiting_list` (`priority_rank`), `call_responses`, `final_schedule`. Double-booking is blocked at the DB layer by `CREATE UNIQUE INDEX uq_technician_slot_active ON final_schedule (technician_id, schedule_date, time_slot) WHERE status = 'scheduled'`.
- **MongoDB (Audit & Conversation Documents):** `call_transcripts` (full multilingual turn history), `extracted_details` (raw text + `ExtractedVisitDetails` JSON), `agent_decision_logs` (`human_handoff`, `decision_reason`, LangSmith `trace_id`).

## 4. Failure Handling Matrix
| Failure Mode | Mitigation Strategy |
|---|---|
| **LLM / STT timeout or invalid JSON** | Retry once with backoff; on failure log error span to LangSmith and auto-create a `human_handoff` ticket without modifying `final_schedule`. |
| **Concurrent double-booking race** | PostgreSQL `UniqueViolation` caught inside `book_slot_safe()`; rolls back transaction cleanly and picks next skilled technician or offers open alternatives. |
| **Webhook duplicate / network drop** | Idempotency check on `(call_sid, turn)` prevents double-processing; failed outbound platform syncs retry via exponential backoff into a Dead-Letter Queue (DLQ) with ops alerting. |
| **Unanswered / dropped telephony call** | `status` webhook logs `no_answer`, schedules up to 2 spaced retries (strictly skipping `do_not_call=true`), then routes to human callback before technician dispatch. |
| **Unknown FAQ / pricing question** | RAG confidence / groundedness gate refuses to guess and routes immediately to `human_handoff` with full transcript context. |
