# AgentCare

An agentic healthcare administration system that coordinates a patient's
non-clinical journey: registration, request triage, department routing,
appointment booking, document collection, confirmations, reminders and follow-up.
Medical decisions always stay with humans.

> **Safety boundary:** AgentCare does not diagnose conditions, prescribe medicines,
> recommend dosages or replace a healthcare professional. Emergency, uncertain or
> sensitive requests are escalated to hospital staff.

> All patient data in this project is synthetic.

## Status

| Phase | Scope | State |
|---|---|---|
| Phase 1 | Complete human-driven application (no AI) | Design done, build starting |
| Phase 2 | AI agents and LLM integration, async background agent runs, React frontend | Planned |

## What it does (phase 1)

**Patients** can register, submit a free-text request ("I need a cardiology
appointment next week, attaching my ECG"), book/reschedule/cancel appointments,
upload documents, and track appointment, document and reminder status.

**Staff and doctors** triage requests (intent and department), book slots, verify
documents, handle escalations and approvals, and manage follow-up tasks.

**Admins** manage departments, doctors, slots and user accounts, and view workflow
and audit history.

Every request moves through a workflow:

```
Triage → Scheduling → Documents → Confirmation → Follow-up
```

with escalation to a human possible at any step. In phase 2, AI agents take over the
same steps under the same rules.

## Architecture

```
Browser ─► nginx ─► FastAPI routes (web)
                        │
                        ▼
                    Services  ──►  Workflow state machine
                        │
                        ▼
                  Repositories ──► PostgreSQL
                        ▲
Worker (APScheduler) ───┘   emails (SMTP), reminders, follow-ups
```

Routes only handle HTTP, services hold the business rules and transactions, and
repositories hold the queries. Phase 2 agents will call the same services as tools.

## Tech stack

| Area | Choice |
|---|---|
| Language | Python 3.13 (managed with uv) |
| Web framework | FastAPI (async) |
| Database | PostgreSQL, SQLAlchemy 2.0 (async), Alembic |
| UI | Jinja2 templates, Bootstrap 5 |
| Auth | Server-side sessions, Argon2, permission-based RBAC |
| Background jobs | APScheduler worker, transactional outbox |
| Email | SMTP (Amazon SES in production, Mailpit locally) |
| Testing | pytest, testcontainers, httpx |
| Quality | Ruff, Pyright, pre-commit, GitHub Actions |
| Deployment | Docker Compose on AWS EC2, nginx, Let's Encrypt |

## Design decisions

Every major decision, with the alternatives considered, is recorded as an
Architecture Decision Record in [`docs/adr`](docs/adr/README.md).

## Getting started

Setup instructions will be added as the application is built.

## License

[Apache License 2.0](LICENSE)
