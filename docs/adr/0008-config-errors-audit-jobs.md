# ADR 0008: Config, error handling, audit logging and background jobs

- Status: Accepted
- Date: 2026-12-06

## Decision
1. **Config**: `pydantic-settings` `Settings` class, validated at startup, secrets as
   `SecretStr`. `.env` is git-ignored; `.env.example` is committed with fake values.
2. **Errors**: domain exceptions (`AppError`, `NotFound`, `PermissionDenied`,
   `Conflict`, `ExternalServiceError`) raised by services and mapped centrally by the
   web layer (404 page, flash + redirect, 500 page with request id). Forms are validated
   with Pydantic and re-rendered with errors.
3. **Retries**: `tenacity` with exponential backoff for transient external errors only.
   Outbox rows track attempts; after 5 they are marked `failed` and shown to admins.
4. **Audit**: explicit `audit.record(ctx, action, entity, metadata)` in the same
   transaction as the change. Covers state changes, approvals and security events.
   Stores ids and changed field names, never document contents, passwords or full
   phone numbers. Append-only, with an admin viewer.
5. **App logs**: standard `logging`, JSON to stdout, request middleware, `request_id` on every line.
6. **Background jobs**: a separate `worker` container (same codebase) running
   APScheduler 3.x. Jobs poll DB tables with `SELECT … FOR UPDATE SKIP LOCKED`:
   outbox sender (30s), reminder dispatcher (1 min), stale workflow detector (hourly),
   session/token cleanup (daily), database backup (nightly).

## Why
- Fail fast on bad config; keep secrets out of the repo (spec rule 6).
- Services stay HTTP-agnostic while users still see friendly errors.
- Audit and change commit together, so there is never one without the other.
- The outbox and reminders tables already are the queue; no extra infrastructure.

## Alternatives considered
- `os.getenv` + dotenv; YAML config files.
- Error codes / `None` returns from services.
- SQLAlchemy event hooks or DB triggers for audit: miss the "why" and the actor.
- FastAPI `BackgroundTasks` (lost on restart, no scheduling); scheduler inside the web
  process (duplicates with multiple workers); Celery + Redis (more infrastructure;
  reconsider with `arq` in phase 2); host cron (outside the repo).

## Consequences
- Each concern lives in one module behind one interface and is easy to swap.
