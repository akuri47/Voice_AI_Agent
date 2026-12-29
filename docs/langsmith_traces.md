# LangSmith Traces — Successful & Failed Run Verification

Generated live against **AWS LangSmith** (`https://aws.api.smith.langchain.com`, project `shramii-voice-ai-agent`).

## Verified Submitted Traces

| Trace Type | Run Name | Run ID | Status | LangSmith URL |
|---|---|---|---|---|
| **Successful Trace** *(Full LLM + LangGraph + PostgreSQL double-booking guard)* | `shramii-test-case-5` | `01a2c1ff-6af8-7042-bf49-188f9598dfe1` | `success` | [Open Successful Trace](https://aws.smith.langchain.com/o/fbf4965d-9427-4b50-9284-7215363aae0b/projects/p/816c5c33-e8d6-460d-86ea-92813e6070f4/r/01a2c1ff-6af8-7042-bf49-188f9598dfe1?poll=true) |
| **Failed Trace** *(Intentional strict-mode LLM failure)* | `shramii-failed-trace-demo` | `01a2c1ff-c2dc-76f4-bca8-072c1ff3fe6e` | `error` | [Open Failed Trace](https://aws.smith.langchain.com/o/fbf4965d-9427-4b50-9284-7215363aae0b/projects/p/816c5c33-e8d6-460d-86ea-92813e6070f4/r/01a2c1ff-c2dc-76f4-bca8-072c1ff3fe6e?poll=true) |

### Additional Verified Test Case Traces (All `success`)
- Case 1 (`shramii-test-case-1`): `01a2c1ff-4b7b-71b4-92c5-011aaf2a5c10` — [View](https://aws.smith.langchain.com/o/fbf4965d-9427-4b50-9284-7215363aae0b/projects/p/816c5c33-e8d6-460d-86ea-92813e6070f4/r/01a2c1ff-4b7b-71b4-92c5-011aaf2a5c10?poll=true)
- Case 2 (`shramii-test-case-2`): `01a2c1ff-4eb1-712c-a02d-64fd8981a829` — [View](https://aws.smith.langchain.com/o/fbf4965d-9427-4b50-9284-7215363aae0b/projects/p/816c5c33-e8d6-460d-86ea-92813e6070f4/r/01a2c1ff-4eb1-712c-a02d-64fd8981a829?poll=true)
- Case 3 (`shramii-test-case-3`): `01a2c1ff-5189-70e1-b908-2aef1cf7686c` — [View](https://aws.smith.langchain.com/o/fbf4965d-9427-4b50-9284-7215363aae0b/projects/p/816c5c33-e8d6-460d-86ea-92813e6070f4/r/01a2c1ff-5189-70e1-b908-2aef1cf7686c?poll=true)
- Case 4 (`shramii-test-case-4`): `01a2c1ff-6341-7189-b321-cd90a08de5b3` — [View](https://aws.smith.langchain.com/o/fbf4965d-9427-4b50-9284-7215363aae0b/projects/p/816c5c33-e8d6-460d-86ea-92813e6070f4/r/01a2c1ff-6341-7189-b321-cd90a08de5b3?poll=true)
- Case 6 (`shramii-test-case-6`): `01a2c1ff-7ef0-71e0-b5af-aeee3ab6ea2a` — [View](https://aws.smith.langchain.com/o/fbf4965d-9427-4b50-9284-7215363aae0b/projects/p/816c5c33-e8d6-460d-86ea-92813e6070f4/r/01a2c1ff-7ef0-71e0-b5af-aeee3ab6ea2a?poll=true)
- Case 7 (`shramii-test-case-7`): `01a2c1ff-8151-7356-81b8-65d05b919754` — [View](https://aws.smith.langchain.com/o/fbf4965d-9427-4b50-9284-7215363aae0b/projects/p/816c5c33-e8d6-460d-86ea-92813e6070f4/r/01a2c1ff-8151-7356-81b8-65d05b919754?poll=true)
- Case 8 (`shramii-test-case-8`): `01a2c1ff-9b41-71a7-b7ce-e75f55ace525` — [View](https://aws.smith.langchain.com/o/fbf4965d-9427-4b50-9284-7215363aae0b/projects/p/816c5c33-e8d6-460d-86ea-92813e6070f4/r/01a2c1ff-9b41-71a7-b7ce-e75f55ace525?poll=true)

## How Both Traces Were Produced
1. **Successful Run (`shramii-test-case-5`):** `uv run python scripts/run_test_cases.py` runs all 8 test cases end-to-end through `calling_node` -> `detail_node` (Gemini structured output) -> `decision_node` (PostgreSQL availability & double-booking guard) -> `human_handoff_node` (MongoDB audit logging).
2. **Failed Run (`shramii-failed-trace-demo`):** `uv run python scripts/run_failed_trace.py` invokes `build_chat_model(settings, force_error=True)` with `strict_error_mode=True` so LangSmith records the `RuntimeError` span (`status: error`). In normal mode (`strict_error_mode=False`), `DetailAgent` catches that error and fails safe to human handoff.
