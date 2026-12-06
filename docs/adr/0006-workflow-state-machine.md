# ADR 0006: Workflow state machine

- Status: Accepted
- Date: 2026-12-06

## Context
A care request moves through triage, scheduling, documents, confirmation and follow-up.
Humans drive it in phase 1; agents drive the same steps in phase 2. Invalid states
(for example "confirmed without an appointment") must be impossible.

## Decision
- `workflow_runs` has two fields:
  - `current_step`: `triage`, `scheduling`, `documents`, `confirmation`, `follow_up`
  - `status`: `active`, `waiting_on_patient`, `escalated`, `completed`, `cancelled`, `failed`
- The intent chosen at triage selects a plan (`WORKFLOW_PLANS`), e.g. book =
  all steps; reschedule/cancel = triage, scheduling, confirmation; documents only =
  triage, documents, confirmation.
- On submit, a rule-based **safety screen** flags emergency phrases, creates an
  escalation and shows the patient an emergency banner.
- Escalation can happen at any step (step kept; approve resumes, reject cancels).
  Patients can cancel any non-final run.
- A single `transition()` function validates every move and, in one transaction,
  updates the run, writes a `workflow_steps` row, writes an `audit_events` row and
  queues side effects. Services change state only through it.
- `workflow_runs.version` enables SQLAlchemy optimistic locking.
- Each step has a handler (Strategy): a human form in phase 1, an agent in phase 2.

## Why
- Step + status avoids an explosion of combined status values.
- One gatekeeper means every move is validated, recorded and audited.
- Agents in phase 2 obey the same rules and cannot skip steps.

## Alternatives considered
- Status changes scattered across services: common and bug-prone.
- `transitions` / `python-statemachine` libraries: hide the logic; awkward with async DB transactions.
- Temporal / Prefect: overkill infrastructure. A phase 2 orchestrator (e.g. LangGraph)
  will call our `transition()`, keeping our tables the source of truth.

## Consequences
- New intents or steps are a table entry; changing the step/status split later needs a data migration.
