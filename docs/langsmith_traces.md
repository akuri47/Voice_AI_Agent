# LangSmith Traces — Successful & Failed Run Guide

The assignment requires sharing **one successful trace** and **one failed trace** from LangSmith.

## How to Generate Both Traces Live

1. Configure `.env` with your real API keys and LangSmith credentials:
   ```env
   LLM_PROVIDER=openai        # or google / groq
   OPENAI_API_KEY=...
   LANGSMITH_TRACING=true
   LANGSMITH_API_KEY=lsv2_...
   LANGSMITH_PROJECT=shramii-voice-ai-agent
   DATABASE_URL=postgresql://postgres:<password>@localhost:5432/shramii_voice_agent
   MONGODB_URI=mongodb://localhost:27017
   ```
2. Run the 8-case batch runner (generates successful end-to-end LangGraph + LangChain + RAG traces):
   ```bash
   uv run python scripts/run_test_cases.py
   ```
3. Run the intentional failed-trace demo (invokes `build_chat_model(..., force_error=True)` with `strict_error_mode=True` so LangSmith records a red `Error` run inside `shramii-voice-ai-agent`):
   ```bash
   uv run python scripts/run_failed_trace.py
   ```

## Submitted Trace Summary *(populate URLs after running steps 2–3 with your LangSmith key)*

| Trace Type | Run Name | Expected Span Behavior | LangSmith URL / Run ID |
|---|---|---|---|
| **Successful Trace** | `shramii-test-case-3` *(or happy reschedule)* | Shows `calling_node` -> `detail_node` (LangChain structured JSON) -> `decision_node` (waitlist backfill) completing cleanly (`status: success`). | *Paste LangSmith trace link after live run* |
| **Failed Trace** | `shramii-failed-trace-demo` | Shows `calling_node` -> `detail_node` throwing `RuntimeError: Simulated LLM failure for LangSmith error trace verification` (`status: error`). | *Paste LangSmith trace link after live run* |

> **Interview Talking Point:** In production (`strict_error_mode=False`), `DetailAgent` catches that exact LLM exception and fails safe to `human_handoff_node` so customers are never dropped, while `strict_error_mode=True` lets us reproduce and inspect hard errors in LangSmith.
