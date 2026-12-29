# Shramii Voice AI Agent — Home Appliance Repair Confirmation & Scheduling System

A multi-agent **Voice AI Agent** built with **LangGraph, LangChain, RAG, LangSmith, PostgreSQL, and MongoDB** to confirm tomorrow's 10 repair visits across 3 technicians and a 4-customer waiting list.

---

## Architecture Overview

1. **Calling Agent (`src/voice_agent/agents/calling_agent.py`):**
   - Delivers the exact IVR prompt: `"Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to reschedule."`
   - Saves every response (`confirmed`, `cancelled`, `reschedule`, `no_answer`, `wrong_key`, `dnd_opt_out`) to PostgreSQL `call_responses`.
2. **Detail Agent (`src/voice_agent/agents/detail_agent.py`):**
   - Follows up with confirmed/rescheduled customers in **English, Hindi (Devanagari), or Hinglish** (text or speech transcription).
   - Uses LangChain `ChatPromptTemplate` + `.with_structured_output(ExtractedVisitDetails)` alongside deterministic guards for **urgent safety hazards** (burning smell/sparks), **Do-Not-Call opt-outs**, **mid-call contradictions** (`"Actually, I will not be home"`), and **ambiguous timing** (`"after lunch, maybe"`).
3. **FAQ & Pricing RAG (`src/voice_agent/rag/faq_retriever.py`):**
   - Retrieves from `data/faq_and_pricing.md` using LangChain `InMemoryVectorStore` (with deterministic offline hybrid retrieval fallback).
   - Refuses to guess when an exact repair quote isn't in the fixed price list (Case 7) and routes cleanly to a human specialist.
4. **Decision Agent (`src/voice_agent/agents/decision_agent.py`):**
   - Assigns skilled technicians without double-booking, promotes skill-compatible waitlisted customers into freed slots, routes urgent/unclear cases to human handoff, and logs a **one-line reason** for every decision.
5. **LangGraph Workflow (`src/voice_agent/graph/workflow.py`):**
   - Connects `calling_node`, `detail_node`, `rag_node`, `decision_node`, and `human_handoff_node` with conditional routing and persistent PostgreSQL + MongoDB state.

---

## Why PostgreSQL vs. MongoDB?

| Store | Data Stored | Why It Belongs Here |
|---|---|---|
| **PostgreSQL** (`db/schema.sql`) | `customers`, `technicians`, `visits`, `waiting_list`, `call_responses`, `final_schedule` | Scheduling requires strict **foreign keys, ACID transactions, and uniqueness constraints**. Double-booking a technician slot is impossible at the DB level thanks to the partial unique index `uq_technician_slot_active` on `(technician_id, schedule_date, time_slot) WHERE status = 'scheduled'`, backed by `UniqueViolation` handling in `PostgresRepository.book_slot_safe()`. |
| **MongoDB** (`src/voice_agent/db/mongo.py`) | `call_transcripts`, `extracted_details`, `agent_decision_logs` | Conversational turn arrays (varying in length and language across English/Hindi/Hinglish), extracted JSON payloads with optional fields, and multi-branch decision audit logs are semi-structured and evolve per call flow—making document storage cleaner and queryable via `{ "human_handoff": true }`. |

---

## Setup Steps

### 1. Prerequisites
- Python `3.12` (managed via `uv`)
- **PostgreSQL** running locally (or cloud Neon/Supabase URL)
- **MongoDB** running locally (or MongoDB Atlas URI)
- An LLM API key (`OPENAI_API_KEY`, `GOOGLE_API_KEY`, or `GROQ_API_KEY`) and a `LANGSMITH_API_KEY`

### 2. Install Dependencies
```bash
uv sync --python 3.12
```

### 3. Configure Environment
Copy `.env.example` to `.env` and fill in your keys and connection strings:
```bash
copy .env.example .env
```

### 4. Initialize & Seed Databases (10 Visits, 3 Technicians, 4 Waitlist)
```bash
uv run python scripts/setup_db.py
```

### 5. Run Tests, 8-Case Verification & LangSmith Failed Trace
```bash
# Run full unit & end-to-end test suite (37 tests)
uv run pytest -v

# Execute all 8 mandatory test cases against PostgreSQL, MongoDB, LLM & LangSmith
uv run python scripts/run_test_cases.py

# Trigger an intentional failed run in LangSmith (required failed trace)
uv run python scripts/run_failed_trace.py
```

### 6. Run Interactive Simulators
```bash
# Terminal CLI simulator
uv run python scripts/run_cli.py

# Interactive Streamlit UI (supports text + optional voice recording)
uv run streamlit run app/streamlit_app.py
```

---

## Key Assignment Deliverables
- **Flow Diagram:** [docs/flow_diagram.md](docs/flow_diagram.md)
- **1-Page Integration Design:** [docs/integration_design.md](docs/integration_design.md) & printable [docs/integration_design_onepager.html](docs/integration_design_onepager.html)
- **10 Fine-Tuning JSONL Samples:** [data/finetuning_samples.jsonl](data/finetuning_samples.jsonl)
- **FAQ & Price List:** [data/faq_and_pricing.md](data/faq_and_pricing.md)
- **LangSmith Trace Guide:** [docs/langsmith_traces.md](docs/langsmith_traces.md)
- **8 Test Case Results:** [docs/test_case_results.md](docs/test_case_results.md)

---

## 20-Minute Review Guide (How Every Piece Works)
1. **Preventing Double-Booking:** `db/schema.sql` defines `uq_technician_slot_active` (`WHERE status = 'scheduled'`). In `PostgresRepository.book_slot_safe()`, inserting/updating `final_schedule` relies on this index; if two calls race for the same technician slot, PostgreSQL raises `UniqueViolation`, which rolls back cleanly and returns `False` so `DecisionAgent` picks another technician or offers open alternatives (Case 5).
2. **Waitlist Skill Matching:** When a visit cancels (Case 3 or DND Case 8), `free_visit_slot()` returns the vacated technician's skills, and `promote_waitlist_for_freed_slot()` scans `waiting_list` in `priority_rank` order, picking only the highest-priority customer whose `appliance_type` is in `tech_skills`.
3. **Deterministic Guardrails + LLM Extraction:** `DetailAgent` runs safety (`burning smell` -> unplug advice), DND (`"Do not call me again"`), and contradiction checks alongside LangChain `.with_structured_output(ExtractedVisitDetails)` so critical safety/legal paths never rely solely on prompt compliance, while still handling arbitrary Hindi, Hinglish, and English phrasing.
4. **Grounded RAG Handoff:** `FAQKnowledgeBase.answer_question()` refuses to guess on un-diagnosed costs like `"How much will the repair cost?"` (Case 7), explicitly says it does not know, and routes to `human_handoff_node`.
