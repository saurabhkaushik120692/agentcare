# ADR 0007: Layered architecture, project layout and patterns

- Status: Accepted
- Date: 2026-12-06

## Context
The spec requires wiring route → service → agent → tool → database. The developer wants
to learn design patterns the Python way and see clearly how layers interact.

## Decision
Layers and responsibilities:

| Layer | Job | Must not |
|---|---|---|
| `web/` routes | parse input, call one service method, render/redirect | business rules, SQL |
| `services/` | one method per use case; rules, ownership; owns the commit | know HTTP/HTML/FastAPI |
| `workflow/` | plans, allowed moves, `transition()` | talk HTTP |
| `repositories/` | queries with eager loading | commit, business rules |
| `models/` | SQLAlchemy tables | logic beyond helpers |
| `schemas/` | Pydantic DTOs | touch the DB |
| `integrations/` | email, file storage adapters | |

Dependency rule: `web → services → (workflow, repositories) → models`. Arrows point inward only.

Layout:
```
app/
  main.py  core/  db/  models/  schemas/  repositories/  services/
  workflow/  integrations/  workers/  web/ (deps.py, routes/, templates/, static/)
migrations/  scripts/seed.py  tests/
```
Phase 2 adds `app/agents/` and `app/tools/`; tools wrap existing services.

Patterns: layered architecture, Repository (`BaseRepository[T]`), Unit of Work
(`AsyncSession`, one commit per use case in services), DTO (Pydantic,
`from_attributes=True`), dependency injection (`Depends` providers), Adapter via
`typing.Protocol` (e.g. `EmailSender`), state machine, transactional outbox, app
factory (`create_app`), Strategy (step handlers).

## Why
- Each layer has one reason to change; agents and a future API reuse services unchanged.
- `Protocol` gives interfaces by shape, which makes fakes in tests trivial.

## Alternatives considered
- Feature folders: scale well for big teams; deferred because the workflow cuts across features.
- Active Record / fat models: ties logic to the ORM.
- Full Clean/Hexagonal architecture: doubles the classes; we borrow only Protocol adapters.
- Auto-commit at the end of each request: background jobs have no request.

## Consequences
- Slightly more files per feature; restructuring later is mostly moving files.
