# Shramii Voice AI Agent Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build and verify the complete Shramii "Voice AI Agent" assignment—3-agent LangGraph system (Calling, Detail, Decision), LangChain structured extraction (Hindi/English), FAQ/Pricing RAG, PostgreSQL + MongoDB persistence, LangSmith traces, all 8 test cases, 10 JSONL samples, 1-page integration design, flow diagram, and demo/review documentation.

**Architecture:** A modular Python package (`src/voice_agent/`) wires `calling_node`, `detail_node`, `rag_node`, `decision_node`, and `human_handoff_node` in a LangGraph `StateGraph`. Deterministic business guards (DTMF validation, safety keywords, DND opt-out, DB-level double-booking locks, waitlist skill matching) wrap LangChain LLM calls (`with_structured_output`) and RAG so behavior stays predictable under edge cases while producing full LangSmith traces.

**Tech Stack:** Python 3.12 (`uv`), `langgraph`, `langchain`, `langchain-core`, `langchain-openai`, `langchain-google-genai`, `langsmith`, `pydantic>=2`, `pydantic-settings`, `psycopg[binary]`, `pymongo`, `streamlit`, `pytest`.

**Spec:** [2026-12-28-voice-ai-agent-design.md](file:///c:/Users/Lenovo/Downloads/assignment%20intern/docs/superpowers/specs/2026-12-28-voice-ai-agent-design.md)

## Global Constraints
- Mock data only: exactly **10 visits booked for tomorrow**, **3 technicians**, and **4 waiting list customers**.
- Calling Agent prompt verbatim: `"Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to reschedule."`
- Save every call response (`confirmed`, `cancelled`, `reschedule`, `no_answer`, `wrong_key`, `dnd_opt_out`).
- Accept Hindi, Hinglish, and English inputs; output structured JSON (`ExtractedVisitDetails`).
- Same technician slot (`technician_id, schedule_date, time_slot`) **cannot** be booked twice (enforced in PostgreSQL + application layer).
- RAG answers from written FAQ + price list only; if not found, state clearly and hand off to a human.
- Every Decision Agent choice must include a **one-line reason** (`decision_reason`).
- Include **10 sample JSONL fine-tuning examples**, **all 8 test cases**, **1 successful + 1 failed LangSmith trace**, **flow diagram**, **1-page integration design**, and **README** explaining DB rationale.

## Review Focus
1. Concurrent/duplicate booking on the same `(technician_id, schedule_date, time_slot)` must trigger PostgreSQL unique constraint protection and recover cleanly with alternative slot selection rather than crashing.
2. Devanagari Hindi (`"कल दोपहर..."`) and Romanized Hinglish (`"Ac thanda nahi kar raha..."`) must normalize to canonical time slot enums while preserving raw text in MongoDB.
3. Waitlist backfill after a cancellation must check `technician.skills` compatibility before assigning a freed technician slot.
4. Mid-conversation overrides (pressing `1` then saying `"Actually, I will not be home"`, saying `"Do not call me again"`, reporting a burning smell, or asking unknown cost mid-detail-collection) must preempt normal slot extraction and route immediately.
5. LLM API timeout or malformed output must log the error cleanly to LangSmith and fall back safely to `human_handoff` without partial/corrupt PostgreSQL commits.

---

### Task 1: Project Scaffolding, Config, Schemas & Fine-Tuning JSONL

**Files:**
- Create: `pyproject.toml`
- Create: `.env.example`
- Create: `.gitignore`
- Create: `src/voice_agent/__init__.py`
- Create: `src/voice_agent/config.py`
- Create: `src/voice_agent/schemas.py`
- Create: `data/finetuning_samples.jsonl`
- Test: `tests/test_schemas_and_jsonl.py`

**Interfaces:**
- Produces in `src/voice_agent/config.py`:
  - `Settings` (Pydantic BaseSettings): `llm_provider`, `llm_model`, `openai_api_key`, `google_api_key`, `groq_api_key`, `langsmith_api_key`, `langsmith_project`, `langsmith_tracing`, `database_url`, `mongodb_uri`, `mongodb_db_name`, `use_mock_llm`
  - `get_settings() -> Settings`
  - `build_chat_model(settings: Settings | None = None, force_error: bool = False) -> BaseChatModel`
  - `build_embeddings(settings: Settings | None = None) -> Embeddings | None`
  - `configure_langsmith(settings: Settings | None = None) -> None`
- Produces in `src/voice_agent/schemas.py`:
  - `SlotEnum` (`"09:00-11:00"`, `"11:00-13:00"`, `"14:00-16:00"`, `"16:00-18:00"`)
  - `CallResponseType` (`"confirmed"`, `"cancelled"`, `"reschedule"`, `"no_answer"`, `"wrong_key"`, `"dnd_opt_out"`)
  - `VisitIntent` (`"confirm"`, `"reschedule"`, `"cancel"`, `"dnd_opt_out"`, `"question"`, `"unclear"`)
  - `ExtractedVisitDetails` (BaseModel: `language_detected`, `intent`, `appliance_type`, `appliance_problem`, `address_landmark`, `preferred_time_slot`, `raw_time_preference`, `is_time_ambiguous`, `is_urgent_safety`, `needs_human_handoff`, `missing_fields`)
  - `RAGResult` (BaseModel: `question`, `found`, `answer`, `matched_sources`, `requires_human_handoff`)
  - `DecisionResult` (BaseModel: `action`, `final_status`, `assigned_technician_id`, `assigned_slot`, `waitlist_promoted_id`, `human_handoff`, `handoff_reason`, `decision_reason`, `alternatives_offered`)
  - `AgentGraphState` (TypedDict for LangGraph shared state)

- [ ] **Step 1: Initialize `uv` project and `pyproject.toml`**
  Pin `requires-python = ">=3.11,<3.13"` (run `uv python install 3.12` if not already cached) and add dependencies: `langgraph`, `langchain`, `langchain-core`, `langchain-openai`, `langchain-google-genai`, `langchain-groq`, `langsmith`, `pydantic>=2.7`, `pydantic-settings`, `psycopg[binary]`, `pymongo`, `python-dotenv`, `streamlit`, `pytest`.

- [ ] **Step 2: Write `.env.example` and `.gitignore`**
  Include template keys for `LLM_PROVIDER`, `OPENAI_API_KEY`, `GOOGLE_API_KEY`, `GROQ_API_KEY`, `LANGSMITH_API_KEY`, `LANGSMITH_TRACING=true`, `LANGSMITH_PROJECT=shramii-voice-ai-agent`, `DATABASE_URL`, `MONGODB_URI`, `MONGODB_DB_NAME=shramii_voice_agent`. Ensure `.env`, `.venv/`, `__pycache__/`, `.pytest_cache/` are gitignored.

- [ ] **Step 3: Write failing schema & JSONL validation tests (`tests/test_schemas_and_jsonl.py`)**
```python
def test_extracted_visit_details_validates_canonical_slot():
    obj = ExtractedVisitDetails(
        language_detected="hi",
        intent="confirm",
        appliance_type="Washing Machine",
        appliance_problem="Drainage blocked",
        address_landmark="Near Ram Mandir",
        preferred_time_slot="11:00-13:00",
    )
    assert obj.preferred_time_slot == SlotEnum.MIDDAY

def test_finetuning_jsonl_has_10_valid_multilingual_examples():
    lines = Path("data/finetuning_samples.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 10
    langs = set()
    for line in lines:
        row = json.loads(line)
        assert len(row["messages"]) == 3
        parsed = ExtractedVisitDetails.model_validate_json(row["messages"][2]["content"])
        langs.add(parsed.language_detected)
    assert {"en", "hi"}.issubset(langs)
```

- [ ] **Step 4: Run test to verify failure**
  Run: `uv run pytest tests/test_schemas_and_jsonl.py -v`
  Expected: FAIL (`ModuleNotFoundError: No module named 'voice_agent'`).

- [ ] **Step 5: Implement `src/voice_agent/config.py`, `src/voice_agent/schemas.py`, and `data/finetuning_samples.jsonl`**
  Create 10 realistic JSONL training examples spanning English, Devanagari Hindi, Hinglish, urgent burning smell, vague `"after lunch, maybe"` time, contradiction, and DND opt-out.

- [ ] **Step 6: Run tests to verify pass and commit**
  Run: `uv run pytest tests/test_schemas_and_jsonl.py -v`
  Expected: PASS (all tests green).
  Commit: `git add pyproject.toml .env.example .gitignore src/ data/finetuning_samples.jsonl tests/test_schemas_and_jsonl.py && git commit -m "feat: scaffold project, config, schemas, and 10 JSONL samples"`

---

### Task 2: Mock Data, PostgreSQL Schema & Repository

**Files:**
- Create: `db/schema.sql`
- Create: `data/mock_seed.json`
- Create: `src/voice_agent/db/__init__.py`
- Create: `src/voice_agent/db/postgres.py`
- Test: `tests/test_postgres_repo.py`

**Interfaces:**
- Consumes: `Settings` (`database_url`), `SlotEnum`, `CallResponseType`
- Produces in `src/voice_agent/db/postgres.py`:
  - `PostgresRepository(database_url: str)`
  - `init_schema(schema_path: Path) -> None`
  - `seed_mock_data(seed_path: Path, schedule_date: date | None = None) -> None`
  - `get_visit_context(visit_id: str) -> dict`
  - `record_call_response(visit_id: str, customer_id: str, dtmf_key: str | None, response_type: CallResponseType, attempt_number: int, agent_reply: str) -> None`
  - `update_visit_status(visit_id: str, status: str, problem_summary: str | None = None, landmark: str | None = None) -> None`
  - `mark_customer_dnd(customer_id: str, visit_id: str) -> None`
  - `get_available_technicians(schedule_date: date, time_slot: str, appliance_type: str) -> list[dict]`
  - `find_open_slots(schedule_date: date, appliance_type: str) -> list[dict]`
  - `book_slot_safe(visit_id: str, technician_id: str, schedule_date: date, time_slot: str, source: str, decision_reason: str) -> bool` (returns `False` cleanly if `UniqueViolation` caught)
  - `free_visit_slot(visit_id: str, reason: str) -> dict | None`
  - `promote_waitlist_for_freed_slot(technician_id: str, schedule_date: date, time_slot: str, tech_skills: list[str]) -> dict | None`
  - `count_rows(table_name: str) -> int`
  - `get_tomorrow_schedule_by_technician(schedule_date: date | None = None) -> list[dict]`

- [ ] **Step 1: Write `db/schema.sql` and `data/mock_seed.json`**
  - `db/schema.sql`: 6 tables (`customers`, `technicians`, `visits`, `waiting_list`, `call_responses`, `final_schedule`) + partial unique index `uq_technician_slot_active ON final_schedule (technician_id, schedule_date, time_slot) WHERE status = 'scheduled'` + commented demo SQL query `SELECT ... ORDER BY t.technician_id, fs.time_slot`.
  - `data/mock_seed.json`: 3 technicians (`T1` AC/Refrigerator, `T2` Washing Machine/Microwave, `T3` multi-skill), 10 initial booked visits for tomorrow (filling `09:00-11:00` and `11:00-13:00` across all 3 technicians so `09:00-11:00` is genuinely full for Case 5, plus visits in `14:00-16:00` and `16:00-18:00`), and 4 waitlisted customers (`W1`–`W4`).

- [ ] **Step 2: Write failing tests in `tests/test_postgres_repo.py`**
```python
def test_seed_counts_and_double_booking_prevented(pg_repo):
    # Verify 10 visits, 3 techs, 4 waitlist seeded; attempting to book an already-scheduled
    # (technician_id, schedule_date, time_slot) returns False via DB UniqueViolation guard.
    assert pg_repo.count_rows("visits") == 10
    assert pg_repo.count_rows("technicians") == 3
    assert pg_repo.count_rows("waiting_list") == 4
    booked = pg_repo.book_slot_safe("V99", "T1", tomorrow(), "09:00-11:00", "rescheduled", "test conflict")
    assert booked is False

def test_waitlist_backfill_respects_technician_skills(pg_repo):
    # Free a T2 slot (Washing Machine / Microwave) and verify waitlist promotion picks
    # the highest-priority compatible customer rather than an incompatible AC customer.
    ...
```

- [ ] **Step 3: Run test to verify failure**
  Run: `uv run pytest tests/test_postgres_repo.py -v`
  Expected: FAIL (`ImportError`).

- [ ] **Step 4: Implement `src/voice_agent/db/postgres.py`**
  Use `psycopg.connect` context managers, explicit transactions for `free_visit_slot` + `promote_waitlist_for_freed_slot`, and handle `psycopg.errors.UniqueViolation` gracefully in `book_slot_safe`.

- [ ] **Step 5: Run tests (against local PostgreSQL test DB or isolated schema) and commit**
  Run: `uv run pytest tests/test_postgres_repo.py -v`
  Expected: PASS.
  Commit: `git add db/schema.sql data/mock_seed.json src/voice_agent/db/ tests/test_postgres_repo.py && git commit -m "feat: add PostgreSQL schema, mock seed, and double-booking-safe repository"`

---

### Task 3: MongoDB Repository & Database Setup CLI

**Files:**
- Create: `src/voice_agent/db/mongo.py`
- Create: `scripts/setup_db.py`
- Test: `tests/test_mongo_repo.py`

**Interfaces:**
- Produces in `src/voice_agent/db/mongo.py`:
  - `MongoRepository(mongodb_uri: str, db_name: str)`
  - `reset_collections() -> None`
  - `save_call_transcript(doc: dict) -> str`
  - `save_extracted_details(doc: dict) -> str`
  - `save_decision_log(doc: dict) -> str`
  - `get_sample_document(collection_name: str = "call_transcripts") -> dict | None`
  - `get_human_handoff_cases() -> list[dict]` (runs `agent_decision_logs.find({"human_handoff": True})`)
- Consumes: `PostgresRepository`, `MongoRepository`, `Settings` in `scripts/setup_db.py`.

- [ ] **Step 1: Write failing tests in `tests/test_mongo_repo.py`**
```python
def test_save_and_query_human_handoff_cases(mongo_repo):
    mongo_repo.save_decision_log({
        "call_id": "C-101", "visit_id": "V6", "customer_id": "CUST-6",
        "action": "ESCALATE", "human_handoff": True,
        "handoff_reason": "Burning smell reported", "decision_reason": "Urgent safety hazard."
    })
    mongo_repo.save_decision_log({
        "call_id": "C-102", "visit_id": "V1", "customer_id": "CUST-1",
        "action": "CONFIRM", "human_handoff": False,
        "decision_reason": "Customer confirmed."
    })
    escalated = mongo_repo.get_human_handoff_cases()
    assert len(escalated) == 1
    assert escalated[0]["visit_id"] == "V6"
```

- [ ] **Step 2: Run test to verify failure**
  Run: `uv run pytest tests/test_mongo_repo.py -v`
  Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement `src/voice_agent/db/mongo.py` and `scripts/setup_db.py`**
  Include an optional in-memory Mongo-compatible test double in `tests/conftest.py` for isolated CI runs, plus live verification against real MongoDB in `scripts/setup_db.py`.

- [ ] **Step 4: Run tests & setup script, then commit**
  Run: `uv run pytest tests/test_mongo_repo.py -v`
  Expected: PASS.
  Commit: `git add src/voice_agent/db/mongo.py scripts/setup_db.py tests/test_mongo_repo.py && git commit -m "feat: add MongoDB repository and unified DB setup script"`

---

### Task 4: FAQ & Price List Document + LangChain RAG Retriever

**Files:**
- Create: `data/faq_and_pricing.md`
- Create: `src/voice_agent/rag/__init__.py`
- Create: `src/voice_agent/rag/faq_retriever.py`
- Test: `tests/test_rag.py`

**Interfaces:**
- Produces in `src/voice_agent/rag/faq_retriever.py`:
  - `FAQKnowledgeBase(faq_path: Path, embeddings=None, llm=None)`
  - `answer_question(question: str, appliance_type: str | None = None) -> RAGResult`

- [ ] **Step 1: Author `data/faq_and_pricing.md`**
  Include concise, realistic sections:
  - Fixed inspection / visiting fee (`₹299`, adjusted in bill if repair proceeds).
  - Fixed-rate minor services (AC general servicing `₹599`, Washing Machine drain filter clean `₹450`, Microwave fuse replacement `₹350`, Refrigerator gas top-up `₹1,800`).
  - Service hours (`09:00–18:00`), 30-day warranty on workmanship, cancellation policy, Hindi/English support.
  - Explicitly state that **major part replacements, compressor/PCB faults, or un-diagnosed general repair totals ("How much will the repair cost?") cannot be quoted without technician inspection**.

- [ ] **Step 2: Write failing tests in `tests/test_rag.py`**
```python
def test_rag_answers_known_visiting_charge(faq_kb):
    res = faq_kb.answer_question("What is the inspection visiting charge?")
    assert res.found is True
    assert "299" in res.answer
    assert res.requires_human_handoff is False

def test_rag_unknown_repair_cost_triggers_human_handoff(faq_kb):
    res = faq_kb.answer_question("How much will the repair cost?")
    assert res.found is False
    assert res.requires_human_handoff is True
    assert "human" in res.answer.lower() or "don't know" in res.answer.lower()
```

- [ ] **Step 3: Run test to verify failure**
  Run: `uv run pytest tests/test_rag.py -v`
  Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 4: Implement `src/voice_agent/rag/faq_retriever.py`**
  Split `faq_and_pricing.md` into Markdown section chunks, store in LangChain `InMemoryVectorStore` (using provider embeddings when live, or deterministic token-overlap scorer when `use_mock_llm=True`), and apply a strict groundedness prompt + uncertainty check so generic/unlisted cost questions return `found=False, requires_human_handoff=True`.

- [ ] **Step 5: Run tests and commit**
  Run: `uv run pytest tests/test_rag.py -v`
  Expected: PASS.
  Commit: `git add data/faq_and_pricing.md src/voice_agent/rag/ tests/test_rag.py && git commit -m "feat: add appliance FAQ/pricing knowledge base and grounded RAG retriever"`

---

### Task 5: Calling Agent & Detail Agent (Hindi/English Structured Output + Guards)

**Files:**
- Create: `src/voice_agent/agents/__init__.py`
- Create: `src/voice_agent/agents/calling_agent.py`
- Create: `src/voice_agent/agents/detail_agent.py`
- Test: `tests/test_calling_agent.py`
- Test: `tests/test_detail_agent.py`

**Interfaces:**
- Consumes: `ExtractedVisitDetails`, `CallResponseType`, `SlotEnum`, `AgentGraphState`, `build_chat_model`
- Produces:
  - `CALLING_PROMPT = "Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to reschedule."`
  - `CallingAgent.handle_turn(state: AgentGraphState) -> dict`
  - `DetailAgent(llm: BaseChatModel).handle_turn(state: AgentGraphState) -> dict`
  - `transcribe_audio(audio_bytes: bytes, mime_type: str, settings: Settings | None = None) -> str` (in `src/voice_agent/agents/detail_agent.py` for Streamlit voice input)

- [ ] **Step 1: Write failing tests in `tests/test_calling_agent.py` and `tests/test_detail_agent.py`**
  - Test CallingAgent on DTMF `"1"`, `"2"`, `"3"`, `"7"` (Case 1 wrong key + retry), `"no_answer"` (Case 2), and `"Do not call me again"` (Case 8).
  - Test `test_hindi_and_hinglish_detail_extraction` and edge cases in `tests/test_detail_agent.py`:
    - English confirmation details -> structured `ExtractedVisitDetails`
    - Hindi Devanagari & Hinglish reschedule details -> canonical slot `14:00-16:00`
    - Contradiction `"Actually, I will not be home"` (Case 3) -> `intent == "cancel"`
    - Vague `"Come sometime after lunch, maybe"` (Case 4) -> `is_time_ambiguous is True`
    - Safety hazard `"burning smell"` / `"jalne ki badbu"` (Case 6) -> `is_urgent_safety is True`
    - Cost question `"How much will the repair cost?"` (Case 7) -> `intent == "question"`
    - Opt-out `"Do not call me again"` (Case 8) -> `intent == "dnd_opt_out"`

- [ ] **Step 2: Run tests to verify failure**
  Run: `uv run pytest tests/test_calling_agent.py tests/test_detail_agent.py -v`
  Expected: FAIL.

- [ ] **Step 3: Implement `calling_agent.py` and `detail_agent.py`**
  - `CallingAgent`: handles verbatim IVR prompt, DTMF normalization (`"1"`, `"2"`, `"3"`, `"no_answer"`, invalid keys), tracks `dtmf_retries`, detects verbal DND opt-out immediately.
  - `DetailAgent`: runs deterministic pre-check for critical safety hazards (burning smell/smoke/sparks) & DND opt-out so nothing dangerous is missed, then invokes LangChain `ChatPromptTemplate | llm.with_structured_output(ExtractedVisitDetails)` to parse English/Hindi/Hinglish text into `ExtractedVisitDetails`, wrapping exceptions cleanly so failures propagate or trigger graceful handoff.

- [ ] **Step 4: Run tests and commit**
  Run: `uv run pytest tests/test_calling_agent.py tests/test_detail_agent.py -v`
  Expected: PASS.
  Commit: `git add src/voice_agent/agents/calling_agent.py src/voice_agent/agents/detail_agent.py tests/test_calling_agent.py tests/test_detail_agent.py && git commit -m "feat: implement CallingAgent and multilingual DetailAgent with safety/DND guards"`

---

### Task 6: Decision Agent & LangGraph StateGraph Workflow

**Files:**
- Create: `src/voice_agent/agents/decision_agent.py`
- Create: `src/voice_agent/graph/__init__.py`
- Create: `src/voice_agent/graph/workflow.py`
- Test: `tests/test_decision_and_graph.py`

**Interfaces:**
- Consumes: `CallingAgent`, `DetailAgent`, `FAQKnowledgeBase`, `PostgresRepository`, `MongoRepository`, `AgentGraphState`
- Produces:
  - `DecisionAgent(pg_repo: PostgresRepository).decide(state: AgentGraphState) -> DecisionResult`
  - `build_voice_agent_graph(pg_repo, mongo_repo, faq_kb, llm) -> CompiledStateGraph`
  - `run_visit_workflow(graph, input_state: dict) -> dict`

- [ ] **Step 1: Write failing tests in `tests/test_decision_and_graph.py`**
  Verify:
  - Graph builds and exports Mermaid diagram (`graph.get_graph().draw_mermaid()`).
  - Case 3 (`"1"` then `"Actually, I will not be home"`) cancels visit, frees slot, promotes skill-compatible waitlisted customer, writes one-line `decision_reason`.
  - Case 5 (requests full `09:00-11:00` slot) refuses double-booking, returns available alternatives (`14:00-16:00` / `16:00-18:00`), writes one-line `decision_reason`.
  - Case 6 (burning smell) & Case 7 (unknown cost) & Case 4 (`"after lunch, maybe"`) route to `human_handoff_node` and log `human_handoff=True` in MongoDB.
  - `test_llm_failure_routes_to_human_handoff_gracefully`: when `build_chat_model(..., force_error=True)` raises, resilience mode routes cleanly to `human_handoff_node` without partial PostgreSQL writes, while strict mode raises for LangSmith failed-trace capture.

- [ ] **Step 2: Run test to verify failure**
  Run: `uv run pytest tests/test_decision_and_graph.py -v`
  Expected: FAIL.

- [ ] **Step 3: Implement `decision_agent.py` and `workflow.py`**
  Wire conditional edges:
  - `calling_node` -> (`detail_node` | `decision_node` | `calling_node` retry | `human_handoff_node`)
  - `detail_node` -> (`rag_node` | `decision_node` | `human_handoff_node`)
  - `rag_node` -> (`decision_node` | `human_handoff_node`)
  - `decision_node` -> (`human_handoff_node` | `END`)
  - `human_handoff_node` -> `END`
  Persist PostgreSQL updates & MongoDB (`call_transcripts`, `extracted_details`, `agent_decision_logs`) cleanly on terminal transitions.

- [ ] **Step 4: Run tests and commit**
  Run: `uv run pytest tests/test_decision_and_graph.py -v`
  Expected: PASS.
  Commit: `git add src/voice_agent/agents/decision_agent.py src/voice_agent/graph/ tests/test_decision_and_graph.py && git commit -m "feat: add DecisionAgent scheduling logic and LangGraph workflow"`

---

### Task 7: CLI, Streamlit Simulator (Text + Voice Input), 8-Test-Case Runner & LangSmith Traces

**Files:**
- Create: `scripts/run_cli.py`
- Create: `scripts/run_test_cases.py`
- Create: `scripts/run_failed_trace.py`
- Create: `app/streamlit_app.py`
- Create: `tests/test_all_8_cases_e2e.py`
- Output generated: `docs/test_case_results.md`

**Interfaces:**
- `scripts/run_test_cases.py`: Seeds fresh 10 visits / 3 techs / 4 waitlist, executes all **8 mandatory test cases** through the compiled LangGraph workflow + real PostgreSQL + MongoDB (with LangSmith tracing enabled when keys are configured), prints tomorrow's PostgreSQL technician schedule, prints MongoDB sample document + human-handoff query results, and writes `docs/test_case_results.md`.
- `scripts/run_failed_trace.py`: Triggers an intentional error run (e.g. invalid structured schema / missing provider or simulated parser crash inside a traced `@traceable` LangGraph run) so LangSmith records a genuine red `Error` run alongside the successful run.
- `app/streamlit_app.py`: Two-panel interactive simulator:
  - Left: Select any of the 10 visits or 8 test presets, press DTMF `1/2/3/7/No Answer`, send English/Hindi/Hinglish text OR record/upload audio (`st.audio_input` transcribed via configured model), see live LangGraph node path, RAG hits, and structured JSON.
  - Right: Live PostgreSQL **Tomorrow's Schedule by Technician** table + **Waitlist** + **MongoDB Human Handoff Cases**.

- [ ] **Step 1: Write `tests/test_all_8_cases_e2e.py` asserting exact outcomes for all 8 assignment test cases**
- [ ] **Step 2: Run E2E test to verify failure before runner scripts exist**
  Run: `uv run pytest tests/test_all_8_cases_e2e.py -v`
- [ ] **Step 3: Implement `scripts/run_cli.py`, `scripts/run_test_cases.py`, `scripts/run_failed_trace.py`, and `app/streamlit_app.py`**
- [ ] **Step 4: Run full pytest suite + `scripts/run_test_cases.py` and verify `docs/test_case_results.md`**
  Run: `uv run pytest -v`
  Expected: All unit & all 8 E2E test cases PASS.
  Commit: `git add scripts/ app/ tests/test_all_8_cases_e2e.py docs/test_case_results.md && git commit -m "feat: add CLI, Streamlit voice/text simulator, and 8-case verification suite"`

---

### Task 8: Integration Design One-Pager, Flow Diagram, LangSmith Trace Docs, README & Demo Script

**Files:**
- Create: `docs/flow_diagram.md`
- Create: `docs/integration_design.md`
- Create: `docs/integration_design_onepager.html`
- Create: `docs/langsmith_traces.md`
- Create: `docs/demo_script.md`
- Create: `README.md`

**Deliverables:**
- `docs/flow_diagram.md`: Exported Mermaid diagram directly from `graph.get_graph().draw_mermaid()` + clean node/edge legend.
- `docs/integration_design.md` & `docs/integration_design_onepager.html`: Crisp 1-page visual system diagram + notes covering:
  1. **APIs:** `POST /api/v1/campaigns/confirmations` (triggered by existing booking platform T-24h), `POST /api/v1/schedule/sync`, `POST /api/v1/handoffs/tickets`.
  2. **Webhooks:** Telephony Gateway (Twilio/Exotel) -> `POST /webhooks/telephony/dtmf`, `POST /webhooks/telephony/speech-turn`, `POST /webhooks/telephony/status` (HMAC signature verification + `call_sid` idempotency).
  3. **Database Tables & Sync:** PostgreSQL (`customers`, `technicians`, `visits`, `waiting_list`, `call_responses`, `final_schedule` with `uq_technician_slot_active`) + MongoDB (`call_transcripts`, `extracted_details`, `agent_decision_logs`).
  4. **Failure Handling:** Telephony retries with DND enforcement, webhook idempotency + Dead Letter Queue (DLQ), PostgreSQL `UniqueViolation` slot-reselection, LLM timeout/schema error -> automatic Human Handoff ticket, RAG low-confidence escalation.
- `docs/langsmith_traces.md`: Recorded successful trace URL/ID and failed trace URL/ID + step-by-step explanation of both.
- `docs/demo_script.md`: Timed 3-minute script hitting every grading item (PostgreSQL schema + tomorrow's schedule query, MongoDB doc + human-handoff query, 8 test cases, RAG, LangSmith traces).
- `README.md`: Complete architecture overview, PostgreSQL vs. MongoDB justification, `uv` setup instructions, test execution, and a concise **20-minute review walkthrough guide** so every module can be explained clearly.

- [ ] **Step 1: Generate Mermaid flow diagram from live compiled graph and author `docs/flow_diagram.md`**
- [ ] **Step 2: Author `docs/integration_design.md` and `docs/integration_design_onepager.html` (verify fits cleanly on 1 printable page)**
- [ ] **Step 3: Execute live LangSmith traces (1 successful + 1 failed via `run_failed_trace.py`) and record links/outputs in `docs/langsmith_traces.md`**
- [ ] **Step 4: Write `docs/demo_script.md` and `README.md`, run final full verification (`uv run pytest -v` + `uv run python scripts/run_test_cases.py`), and commit**
  Commit: `git add docs/ README.md && git commit -m "docs: add flow diagram, 1-page integration design, LangSmith traces, demo script, and README"`
