# LangGraph Agent Flow Diagram

Exported directly from `build_voice_agent_graph(...).get_graph().draw_mermaid()`:

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	calling_node(calling_node)
	detail_node(detail_node)
	rag_node(rag_node)
	decision_node(decision_node)
	human_handoff_node(human_handoff_node)
	__end__([<p>__end__</p>]):::last
	__start__ --> calling_node;
	calling_node -.-> __end__;
	calling_node -.-> decision_node;
	calling_node -.-> detail_node;
	calling_node -.-> human_handoff_node;
	decision_node -.-> __end__;
	decision_node -.-> human_handoff_node;
	detail_node -.-> decision_node;
	detail_node -.-> human_handoff_node;
	detail_node -.-> rag_node;
	rag_node -.-> __end__;
	rag_node -.-> decision_node;
	rag_node -.-> human_handoff_node;
	human_handoff_node --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```

## Node & Conditional Edge Summary

| Node | Responsibility | Outgoing Conditional Routes |
|---|---|---|
| `calling_node` | Plays exact IVR prompt (`"Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to reschedule."`), handles DTMF `1/2/3/no_answer/wrong_key` & verbal DND, saves every response in PostgreSQL `call_responses`. | `1` or `3` -> `detail_node`<br>`2`, `no_answer`, `wrong_key` (single turn), `dnd_opt_out` -> `decision_node`<br>Max invalid retries -> `decision_node` (handoff) or `human_handoff_node` |
| `detail_node` | Accepts English, Hindi, or Hinglish text/speech transcript; enforces safety & DND guards; extracts `ExtractedVisitDetails` JSON via LangChain `.with_structured_output()`. | Urgent safety (`burning smell`) -> `human_handoff_node`<br>Question (`"How much will the repair cost?"`) -> `rag_node`<br>Complete / Cancel contradiction / Vague time / DND -> `decision_node` |
| `rag_node` | Searches `data/faq_and_pricing.md` (`InMemoryVectorStore` / hybrid fallback) with strict groundedness check. | Known FAQ/price -> `decision_node`<br>Unknown / un-diagnosed cost -> `human_handoff_node` |
| `decision_node` | Checks PostgreSQL technician skills & slot availability, prevents double-booking (`uq_technician_slot_active`), backfills freed slots from `waiting_list`, records a 1-line `decision_reason`. | Needs human follow-up (`human_handoff=True`) -> `human_handoff_node`<br>Resolved (`confirmed`, `rescheduled`, `cancelled`, `dnd_cancelled`, `retry`) -> `__end__` (persists MongoDB docs) |
| `human_handoff_node` | Formats structured escalation ticket, updates PostgreSQL visit status to `human_handoff`, and logs `human_handoff: true` in MongoDB `agent_decision_logs`. | Always terminates -> `__end__` |
