# Architecture Decision Records

Each file records one architecture decision for AgentCare: the context, what we chose,
the alternatives we rejected and why, and the consequences.

Accepted ADRs are not edited. If a decision changes, a new ADR supersedes the old one.

| ADR | Title | Status |
|---|---|---|
| [0001](0001-backend-framework-fastapi.md) | Use FastAPI as the backend framework | Accepted |
| [0002](0002-database-postgres-async-sqlalchemy-alembic.md) | PostgreSQL, async SQLAlchemy 2.0 and Alembic | Accepted |
| [0003](0003-ui-jinja2-bootstrap.md) | Server-rendered Jinja2 UI with Bootstrap 5 | Accepted |
| [0004](0004-auth-sessions-rbac.md) | Server-side sessions, permission-based RBAC and RequestContext | Accepted |
| [0005](0005-data-model.md) | Phase 1 data model | Accepted |
| [0006](0006-workflow-state-machine.md) | Workflow state machine | Accepted |
| [0007](0007-layered-architecture-and-patterns.md) | Layered architecture, project layout and patterns | Accepted |
| [0008](0008-config-errors-audit-jobs.md) | Config, error handling, audit logging and background jobs | Accepted |
| [0009](0009-email-and-deployment.md) | Email delivery and deployment on EC2 | Accepted |
| [0010](0010-testing-and-tooling.md) | Testing and tooling | Accepted |
| [0011](0011-login-session-details.md) | Login, session and CSRF details (refines 0004) | Accepted |
| [0012](0012-registration-activation-email-outbox.md) | Registration, activation links and the email outbox (refines 0004, 0005, 0008) | Accepted |
| [0013](0013-password-reset.md) | Password reset (refines 0012) | Accepted |
| [0014](0014-departments-care-requests-triage.md) | Departments, care requests and triage (refines 0005, 0006, 0007) | Accepted |

## Template

```markdown
# ADR NNNN: Title

- Status: Proposed | Accepted | Superseded by ADR XXXX
- Date: YYYY-MM-DD

## Context
## Decision
## Why
## Alternatives considered
## Consequences
```
