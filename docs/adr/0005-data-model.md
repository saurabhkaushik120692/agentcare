# ADR 0005: Phase 1 data model

- Status: Accepted
- Date: 2026-12-06

## Context
The spec suggests 11 entities. Requirements for walk-in registration, approvals,
missing-document checks, retries and persisted workflow state need a few more.

## Decision
18 tables, grouped by area:

- **Identity**: `users`, `user_sessions`, `user_tokens`, `patient_profiles`
- **Hospital setup**: `departments`, `doctors` (optional `user_id`), `appointment_slots`,
  `department_required_documents`
- **Patient journey**: `care_requests` (free text, intent, department),
  `workflow_runs`, `workflow_steps`, `appointments`, `patient_documents`
- **Follow-up and communication**: `reminders` (patient-facing), `follow_up_tasks`
  (staff-facing, kept separate), `email_outbox`
- **Oversight**: `escalations` (type `escalation` or `approval`, `requested_action`
  JSONB), `audit_events` (append-only)

Key rules:
- **Walk-ins**: staff searches by email/phone, then creates user + profile with no
  password; an emailed one-time activation link (via `user_tokens`, 72h expiry) lets the
  patient set a password. The same table handles password reset and email verification.
- **Double-booking** is blocked by a partial unique index (one booked appointment per slot).
- **Reschedule** creates a new appointment row linked by `rescheduled_from_id`.
- **Duplicate documents** are detected by unique (`patient_id`, `checksum`).
- **Confirmations** carry an appointment `reference_code`.
- **Email** uses the transactional outbox: written in the same transaction as the change.
- `care_requests` has no status column; the patient-facing status is derived from the latest run.

Conventions: `bigint` primary keys; `timestamptz` in UTC; status values as Python
`StrEnum` stored as text with CHECK constraints; `created_at`/`updated_at` mixin;
deactivate (`is_active`) rather than delete; uploaded files on a Docker volume with
only metadata in the database.

## Why
- `care_requests` (what was asked) is separate from `workflow_runs` (how it is processed),
  so retries create new runs and keep history.
- `workflow_steps` persists each step's actor, input, output and attempt: the visible
  hand-off between steps (humans now, agents in phase 2).
- Database constraints catch races that code checks miss.

## Alternatives considered
- One merged request/run table: simpler, but retries overwrite history.
- Editing appointments in place on reschedule: loses the trail.
- UUID keys: hide counts, harder to read while debugging. Ownership checks cover guessing.
- Native Postgres enums: painful to change in migrations.
- Setting a password on first login for walk-ins: allows account takeover by anyone who knows the email.

## Consequences
- Future tables (`llm_calls`, `doctor_schedules`, consents, insurance, billing) attach
  to existing tables without changing them.
