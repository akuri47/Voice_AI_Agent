# LangGraph Agent Flow Diagram

Derived from `build_voice_agent_graph(...).get_graph()` (formatted cleanly for universal Mermaid rendering):

```mermaid
flowchart TD
    start_node(["Start Call"]) --> calling_node["calling_node (Calling Agent)"]
    calling_node -.->|"DND blocked"| end_node(["End"])
    calling_node -.->|"DTMF 1 (Confirm) or 3 (Reschedule)"| detail_node["detail_node (Detail Agent)"]
    calling_node -.->|"DTMF 2 (Cancel), no_answer, wrong_key, or DND"| decision_node["decision_node (Decision Agent)"]
    detail_node -.->|"Question / Pricing FAQ"| rag_node["rag_node (FAQ & Pricing RAG)"]
    detail_node -.->|"Urgent Safety (burning smell) or LLM Error"| human_handoff_node["human_handoff_node (Human Escalation)"]
    detail_node -.->|"Extracted JSON, Cancel Contradiction, Vague Time, or DND"| decision_node
    rag_node -.->|"Known FAQ / Fixed Price"| end_node
    rag_node -.->|"Unknown Cost / Out of Scope"| human_handoff_node
    decision_node -.->|"Confirmed, Rescheduled, Cancelled, DND, or Retry"| end_node
    decision_node -.->|"Full Slot, Vague Slot, No Answer, or Max Retries"| human_handoff_node
    human_handoff_node --> end_node
```

## Node & Conditional Edge Summary

| Node | Responsibility | Outgoing Conditional Routes |
|---|---|---|
| `calling_node` | Checks `do_not_call`, plays exact IVR prompt (`"Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to reschedule."`), handles DTMF `1/2/3/no_answer/wrong_key` & verbal DND, saves every response in PostgreSQL `call_responses`. | `do_not_call=True` -> `End`<br>`1` or `3` -> `detail_node`<br>`2`, `no_answer`, `wrong_key`, `dnd_opt_out` -> `decision_node` |
| `detail_node` | Accepts English, Hindi, or Hinglish text/speech transcript; enforces safety & DND guards; extracts `ExtractedVisitDetails` JSON via LangChain `.with_structured_output()`. | Urgent safety (`burning smell`) or LLM error -> `human_handoff_node`<br>Question (`"How much will the repair cost?"`) -> `rag_node`<br>Complete / Cancel contradiction / Vague time / DND -> `decision_node` |
| `rag_node` | Searches `data/faq_and_pricing.md` (`InMemoryVectorStore` / hybrid fallback) with strict groundedness check. | Known FAQ / fixed price -> `End` (without altering booking)<br>Unknown / un-diagnosed cost -> `human_handoff_node` |
| `decision_node` | Checks PostgreSQL technician skills & slot availability, prevents double-booking (`uq_technician_slot_active`), backfills freed slots atomically from `waiting_list`, records a 1-line `decision_reason`. | Needs human follow-up (`human_handoff=True`) -> `human_handoff_node`<br>Resolved (`confirmed`, `rescheduled`, `cancelled`, `dnd_cancelled`, `retry`) -> `End` (persists MongoDB docs) |
| `human_handoff_node` | Formats structured escalation ticket, updates PostgreSQL visit status to `human_handoff`, and logs `human_handoff: true` in MongoDB `agent_decision_logs`. | Always terminates -> `End` |
