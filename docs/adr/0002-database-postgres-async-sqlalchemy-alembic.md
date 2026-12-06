# ADR 0002: PostgreSQL, async SQLAlchemy 2.0 and Alembic

- Status: Accepted
- Date: 2026-12-05

## Context
We need a persistent SQL database that handles concurrent writes from the web app
and a background worker, supports flexible workflow state, and runs identically in
development, tests and production (Docker on EC2). The whole application is async.

## Decision
- **PostgreSQL** in a Docker container.
- **SQLAlchemy 2.0** typed ORM (`Mapped[...]`) in **async** mode: `AsyncSession` + `asyncpg`.
- **Alembic** migrations, using the async template.
- Routes, services and repositories are all `async def`.

## Why
- Postgres handles concurrent writers, has JSONB (for `WorkflowRun.state`), partial
  unique indexes and `FOR UPDATE SKIP LOCKED`, and can add `pgvector` in phase 2.
- SQLAlchemy is the standard Python ORM; its `Session` is a Unit of Work.
- Alembic gives versioned, reviewable schema changes.
- Fully async keeps one consistent model; the developer already knows async/await.

## Rules that come with async
- Relationships use `lazy="raise"`; related data is loaded explicitly with `selectinload`.
- Session factory uses `expire_on_commit=False`.
- Never block the event loop: password hashing and file IO go through `run_in_threadpool`.

## Alternatives considered
- **SQLite**: zero setup, but whole-file write locks and behavior that differs from production.
- **MySQL**: workable, but weaker JSON support and no pgvector path.
- **SQLModel**: less code, but merges DB models and API schemas, hiding the DTO separation.
- **Raw SQL**: deep SQL learning, too much boilerplate for the timeline.
- **`create_all()` without migrations**: breaks on the first schema change in production.
- **Sync SQLAlchemy**: simpler first ORM lesson, rejected in favor of one async model.

## Consequences
- Async ORM pitfalls (lazy loading, expiry) must be understood; tooling makes them loud.
- Changing database engine later is cheap; changing ORM is expensive, so data access
  stays behind repositories.
