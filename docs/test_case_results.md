# Shramii Voice AI Agent — 8 Test Case Execution Results

## Test Case Matrix

| Case | Behaviour | Visit | Outcome | Human Handoff | One-Line Decision Reason |
|---|---|---|---|---|---|
| Case 1 | Presses 7 (Wrong Key) | `V9` | `wrong_key` | `False` | Saved invalid keypad entry and prompted customer to press 1, 2, or 3. |
| Case 2 | Does not answer | `V2` | `no_answer` | `True` | Customer did not answer; marked unconfirmed and queued callback before dispatching technician. |
| Case 3 | Presses 1, then says 'Actually, I will not be home' | `V1` | `cancelled` | `False` | Visit cancelled; freed 09:00-11:00 on T1 filled from waitlist W1. |
| Case 4 | Says 'Come sometime after lunch, maybe' | `V4` | `reschedule` | `True` | Unclear time preference or missing visit details. Routed immediately to human handoff. |
| Case 5 | Asks for a slot that is already full | `V7` | `reschedule` | `True` | Requested 09:00-11:00 is full; prevented double-booking and offered 14:00-16:00 (T3). |
| Case 6 | Reports a burning smell from the appliance | `V5` | `confirmed` | `True` | Urgent safety hazard reported; advised unplugging and escalated immediately to human supervisor. |
| Case 7 | Asks 'How much will the repair cost?' (unknown) | `V8` | `confirmed` | `True` | Customer asked a question outside the FAQ/price list; avoided guessing and passed to human agent. |
| Case 8 | Says 'Do not call me again' | `V10` | `dnd_opt_out` | `False` | Customer opted out ('Do not call me again'); marked DND in PostgreSQL and cancelled visit, backfilling freed slot with W2. |

## Detailed Per-Case Outputs

### Case 1: Presses 7 (Wrong Key)
- **Visit:** `V9` (`CUST-9`)
- **DTMF:** `7` | **Utterance:** `None`
- **Agent Reply:** Sorry, '7' is not a valid option. Please press 1 to confirm tomorrow's visit, 2 to cancel, or 3 to reschedule.
- **Decision Reason:** Saved invalid keypad entry and prompted customer to press 1, 2, or 3.
- **Human Handoff:** `False` (N/A)

### Case 2: Does not answer
- **Visit:** `V2` (`CUST-2`)
- **DTMF:** `no_answer` | **Utterance:** `None`
- **Agent Reply:** No answer from customer. Visit marked unconfirmed and queued for callback before dispatch.
- **Decision Reason:** Customer did not answer; marked unconfirmed and queued callback before dispatching technician.
- **Human Handoff:** `True` (Customer did not answer confirmation call.)

### Case 3: Presses 1, then says 'Actually, I will not be home'
- **Visit:** `V1` (`CUST-1`)
- **DTMF:** `1` | **Utterance:** `Actually, I will not be home`
- **Agent Reply:** Got it—since you will not be home tomorrow, I have cancelled your booked visit and opened the slot for our waiting list.
- **Decision Reason:** Visit cancelled; freed 09:00-11:00 on T1 filled from waitlist W1.
- **Human Handoff:** `False` (N/A)

### Case 4: Says 'Come sometime after lunch, maybe'
- **Visit:** `V4` (`CUST-4`)
- **DTMF:** `3` | **Utterance:** `Come sometime after lunch, maybe`
- **Agent Reply:** Your preferred timing and visit details are a bit unclear. Let me pass this to a human coordinator to confirm an exact 2-hour slot with you.
- **Decision Reason:** Unclear time preference or missing visit details. Routed immediately to human handoff.
- **Human Handoff:** `True` (Unclear time preference or missing visit details.)

### Case 5: Asks for a slot that is already full
- **Visit:** `V7` (`CUST-7`)
- **DTMF:** `3` | **Utterance:** `Refrigerator door seal loose, opposite TDI Mall, reschedule to 9 to 11 AM.`
- **Agent Reply:** Sorry, your requested slot is already full. Available open slots tomorrow: 14:00-16:00 (T3).
- **Decision Reason:** Requested 09:00-11:00 is full; prevented double-booking and offered 14:00-16:00 (T3).
- **Human Handoff:** `True` (Requested slot 09:00-11:00 is full across all skilled technicians.)

### Case 6: Reports a burning smell from the appliance
- **Visit:** `V5` (`CUST-5`)
- **DTMF:** `1` | **Utterance:** `There is a burning smell coming from my microwave near Apollo Pharmacy.`
- **Agent Reply:** SAFETY ALERT: Please switch off and unplug the appliance immediately for your safety. I am escalating this urgent issue to a human specialist right away.
- **Decision Reason:** Urgent safety hazard reported; advised unplugging and escalated immediately to human supervisor.
- **Human Handoff:** `True` (Customer reported urgent safety hazard (burning smell / electrical risk).)

### Case 7: Asks 'How much will the repair cost?' (unknown)
- **Visit:** `V8` (`CUST-8`)
- **DTMF:** `1` | **Utterance:** `How much will the repair cost?`
- **Agent Reply:** I don't know the exact answer or repair cost from our FAQ and fixed price list. I am passing your request to a human specialist so they can give you an accurate quote.
- **Decision Reason:** Customer asked a question outside the FAQ/price list; avoided guessing and passed to human agent.
- **Human Handoff:** `True` (FAQ/Pricing RAG could not answer: 'How much will the repair cost?')

### Case 8: Says 'Do not call me again'
- **Visit:** `V10` (`CUST-10`)
- **DTMF:** `1` | **Utterance:** `Do not call me again`
- **Agent Reply:** I understand and apologize for the disturbance. I have added your number to our Do-Not-Call list and cancelled automated follow-ups.
- **Decision Reason:** Customer opted out ('Do not call me again'); marked DND in PostgreSQL and cancelled visit, backfilling freed slot with W2.
- **Human Handoff:** `False` (N/A)

## PostgreSQL — Tomorrow's Schedule by Technician

| Technician | Slot | Visit | Customer | Appliance | Source | Decision Reason |
|---|---|---|---|---|---|---|
| T1 (Rajesh Sharma) | `09:00-11:00` | `V-W1` | Rahul Verma | AC | `waitlist_backfill` | Freed 09:00-11:00 slot on T1 filled from waiting list W1 (Rahul Verma, rank 1, AC). |
| T1 (Rajesh Sharma) | `11:00-13:00` | `V4` | Sneha Joshi | AC | `initial_booking` | Pre-booked slot pending customer confirmation call. |
| T1 (Rajesh Sharma) | `14:00-16:00` | `V7` | Karan Malhotra | Refrigerator | `initial_booking` | Pre-booked slot pending customer confirmation call. |
| T1 (Rajesh Sharma) | `16:00-18:00` | `V9` | Deepak Yadav | AC | `initial_booking` | Pre-booked slot pending customer confirmation call. |
| T2 (Amit Verma) | `09:00-11:00` | `V2` | Priya Nair | Washing Machine | `initial_booking` | Pre-booked slot pending customer confirmation call. |
| T2 (Amit Verma) | `11:00-13:00` | `V5` | Vikram Rao | Microwave | `initial_booking` | Pre-booked slot pending customer confirmation call. |
| T2 (Amit Verma) | `14:00-16:00` | `V8` | Ananya Singh | Microwave | `initial_booking` | Pre-booked slot pending customer confirmation call. |
| T3 (Suresh Patel) | `09:00-11:00` | `V3` | Rohan Gupta | Refrigerator | `initial_booking` | Pre-booked slot pending customer confirmation call. |
| T3 (Suresh Patel) | `11:00-13:00` | `V6` | Neha Kapoor | Washing Machine | `initial_booking` | Pre-booked slot pending customer confirmation call. |
| T3 (Suresh Patel) | `16:00-18:00` | `V-W2` | Kavita Deshmukh | Washing Machine | `waitlist_backfill` | Freed 16:00-18:00 slot on T3 filled from waiting list W2 (Kavita Deshmukh, rank 2, Washing Machine). |

## MongoDB — Sample Saved Transcript Document

```json
{
  "_id": "6b32a79214369f322b023811",
  "call_id": "TEST-CASE-8",
  "visit_id": "V10",
  "customer_id": "CUST-10",
  "language": "en",
  "turns": [
    {
      "speaker": "agent",
      "text": "Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to reschedule.",
      "timestamp": "2026-12-28T18:16:50.356367+00:00"
    },
    {
      "speaker": "customer",
      "text": "Do not call me again",
      "timestamp": "2026-12-28T18:16:50.356367+00:00"
    },
    {
      "speaker": "agent",
      "text": "I understand and apologize for the disturbance. I have added your number to our Do-Not-Call list and cancelled automated follow-ups.",
      "timestamp": "2026-12-28T18:16:50.356367+00:00"
    }
  ],
  "outcome": "dnd_opt_out",
  "human_handoff": false,
  "created_at": "2026-12-28T18:16:50.711174+00:00"
}
```

## MongoDB — Cases Sent to Human (5 documents)

```json
[
  {
    "_id": "6b32a79214369f322b023810",
    "call_id": "TEST-CASE-7",
    "visit_id": "V8",
    "customer_id": "CUST-8",
    "action": "HUMAN_HANDOFF",
    "final_status": "human_handoff",
    "assigned_technician_id": null,
    "assigned_slot": null,
    "waitlist_promoted_id": null,
    "alternatives_offered": [],
    "human_handoff": true,
    "handoff_reason": "FAQ/Pricing RAG could not answer: 'How much will the repair cost?'",
    "decision_reason": "Customer asked a question outside the FAQ/price list; avoided guessing and passed to human agent.",
    "trace_id": null,
    "created_at": "2026-12-28T18:16:50.134892+00:00"
  },
  {
    "_id": "6b32a78914369f322b02380d",
    "call_id": "TEST-CASE-6",
    "visit_id": "V5",
    "customer_id": "CUST-5",
    "action": "HUMAN_HANDOFF",
    "final_status": "human_handoff",
    "assigned_technician_id": null,
    "assigned_slot": null,
    "waitlist_promoted_id": null,
    "alternatives_offered": [],
    "human_handoff": true,
    "handoff_reason": "Customer reported urgent safety hazard (burning smell / electrical risk).",
    "decision_reason": "Urgent safety hazard reported; advised unplugging and escalated immediately to human supervisor.",
    "trace_id": null,
    "created_at": "2026-12-28T18:16:41.255281+00:00"
  },
  {
    "_id": "6b32a78814369f322b02380a",
    "call_id": "TEST-CASE-5",
    "visit_id": "V7",
    "customer_id": "CUST-7",
    "action": "SLOT_FULL_ALTERNATIVES",
    "final_status": "human_handoff",
    "assigned_technician_id": null,
    "assigned_slot": null,
    "waitlist_promoted_id": null,
    "alternatives_offered": [
      "14:00-16:00 (T3)"
    ],
    "human_handoff": true,
    "handoff_reason": "Requested slot 09:00-11:00 is full across all skilled technicians.",
    "decision_reason": "Requested 09:00-11:00 is full; prevented double-booking and offered 14:00-16:00 (T3).",
    "trace_id": null,
    "created_at": "2026-12-28T18:16:40.692485+00:00"
  },
  {
    "_id": "6b32a78214369f322b023807",
    "call_id": "TEST-CASE-4",
    "visit_id": "V4",
    "customer_id": "CUST-4",
    "action": "HUMAN_HANDOFF",
    "final_status": "human_handoff",
    "assigned_technician_id": null,
    "assigned_slot": null,
    "waitlist_promoted_id": null,
    "alternatives_offered": [],
    "human_handoff": true,
    "handoff_reason": "Unclear time preference or missing visit details.",
    "decision_reason": "Unclear time preference or missing visit details. Routed immediately to human handoff.",
    "trace_id": null,
    "created_at": "2026-12-28T18:16:34.462197+00:00"
  },
  {
    "_id": "6b32a77a14369f322b023801",
    "call_id": "TEST-CASE-2",
    "visit_id": "V2",
    "customer_id": "CUST-2",
    "action": "UNCONFIRMED_CALLBACK",
    "final_status": "unconfirmed",
    "assigned_technician_id": null,
    "assigned_slot": null,
    "waitlist_promoted_id": null,
    "alternatives_offered": [],
    "human_handoff": true,
    "handoff_reason": "Customer did not answer confirmation call.",
    "decision_reason": "Customer did not answer; marked unconfirmed and queued callback before dispatching technician.",
    "trace_id": null,
    "created_at": "2026-12-28T18:16:26.437779+00:00"
  }
]
```