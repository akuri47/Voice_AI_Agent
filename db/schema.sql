-- Shramii Voice AI Agent — PostgreSQL Schema
-- Enforces relational integrity and hard DB-level double-booking prevention.

CREATE TABLE IF NOT EXISTS customers (
    customer_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    phone TEXT NOT NULL,
    preferred_language TEXT NOT NULL DEFAULT 'en',
    address_line TEXT NOT NULL,
    landmark TEXT NOT NULL,
    do_not_call BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS technicians (
    technician_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    skills TEXT[] NOT NULL,
    active BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE IF NOT EXISTS visits (
    visit_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL REFERENCES customers(customer_id) ON DELETE CASCADE,
    appliance_type TEXT NOT NULL,
    problem_summary TEXT NOT NULL,
    visit_date DATE NOT NULL,
    requested_slot TEXT NOT NULL,
    status TEXT NOT NULL CHECK (
        status IN (
            'booked',
            'confirmed',
            'rescheduled',
            'cancelled',
            'unconfirmed',
            'dnd_cancelled',
            'human_handoff'
        )
    ),
    assigned_technician_id TEXT REFERENCES technicians(technician_id),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS waiting_list (
    waitlist_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL REFERENCES customers(customer_id) ON DELETE CASCADE,
    appliance_type TEXT NOT NULL,
    problem_summary TEXT NOT NULL,
    preferred_slot TEXT NOT NULL,
    priority_rank INTEGER NOT NULL UNIQUE,
    status TEXT NOT NULL CHECK (status IN ('waiting', 'assigned', 'expired')),
    assigned_visit_id TEXT REFERENCES visits(visit_id)
);

CREATE TABLE IF NOT EXISTS call_responses (
    response_id BIGSERIAL PRIMARY KEY,
    visit_id TEXT NOT NULL REFERENCES visits(visit_id) ON DELETE CASCADE,
    customer_id TEXT NOT NULL REFERENCES customers(customer_id) ON DELETE CASCADE,
    dtmf_key TEXT,
    response_type TEXT NOT NULL CHECK (
        response_type IN (
            'confirmed',
            'cancelled',
            'reschedule',
            'no_answer',
            'wrong_key',
            'dnd_opt_out'
        )
    ),
    attempt_number INTEGER NOT NULL DEFAULT 1,
    agent_reply TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS final_schedule (
    schedule_id BIGSERIAL PRIMARY KEY,
    visit_id TEXT NOT NULL UNIQUE REFERENCES visits(visit_id) ON DELETE CASCADE,
    technician_id TEXT NOT NULL REFERENCES technicians(technician_id),
    schedule_date DATE NOT NULL,
    time_slot TEXT NOT NULL,
    source TEXT NOT NULL CHECK (
        source IN ('initial_booking', 'original_confirmed', 'rescheduled', 'waitlist_backfill')
    ),
    status TEXT NOT NULL CHECK (status IN ('scheduled', 'cancelled')),
    decision_reason TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Hard guarantee: the same technician cannot hold two active scheduled visits in the same date + slot.
CREATE UNIQUE INDEX IF NOT EXISTS uq_technician_slot_active
ON final_schedule (technician_id, schedule_date, time_slot)
WHERE status = 'scheduled';

-- Demo Query: Tomorrow's final schedule listed by technician and time slot
-- SELECT
--     t.technician_id,
--     t.name AS technician_name,
--     fs.schedule_date,
--     fs.time_slot,
--     v.visit_id,
--     c.name AS customer_name,
--     c.landmark,
--     v.appliance_type,
--     v.problem_summary,
--     fs.source,
--     fs.status,
--     fs.decision_reason
-- FROM final_schedule fs
-- JOIN technicians t ON fs.technician_id = t.technician_id
-- JOIN visits v ON fs.visit_id = v.visit_id
-- JOIN customers c ON v.customer_id = c.customer_id
-- WHERE fs.schedule_date = CURRENT_DATE + 1
--   AND fs.status = 'scheduled'
-- ORDER BY t.technician_id, fs.time_slot;
