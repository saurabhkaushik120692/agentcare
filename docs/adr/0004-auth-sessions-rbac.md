# ADR 0004: Server-side sessions, permission-based RBAC and RequestContext

- Status: Accepted
- Date: 2026-12-05

## Context
Roles: patient, staff, doctor, admin. The spec requires role enforcement in backend
code, and patients must only see their own data. Phase 2 agents will call services
directly, outside any HTTP request.

## Decision
1. **Passwords**: Argon2 via `pwdlib`, hashed in the thread pool.
2. **Sessions**: server-side rows in `user_sessions` (hashed random token, user, expiry,
   CSRF token). The browser holds only the token in an `HttpOnly`, `SameSite=Lax`
   cookie; `Secure` is a setting (true in production).
3. **CSRF**: synchronizer token in every form, checked on every POST.
4. **RBAC**: `Role` and `Perm` enums with a `ROLE_PERMS` mapping in code. Routes declare
   `Depends(require_perm(Perm.X))`. Doctor has staff permissions for now.
5. **Ownership** is checked inside services. Other users' records return 404, not 403.
6. **RequestContext** (`actor`, `request_id`) is injected into service classes
   (`Service(db, ctx)`) by provider functions in `web/deps.py`, the composition root.
   Services never import FastAPI. Background and agent jobs build the context themselves.
7. A single `ContextVar` carries `request_id` for log correlation only.
8. Patients self-register; staff can register walk-ins (see ADR 0005); admin creates
   staff/doctor/admin accounts; the first admin comes from the seed script.

## Why
- Server-side sessions can be revoked instantly (logout, deactivation).
- Permissions, not role names, in routes: changing a role's powers is a one-line change.
- Ownership in services protects every caller: Jinja routes, a future API, and agents.
- Explicit context injection is testable and works without HTTP.

## Alternatives considered
- **JWT**: cannot be revoked early without a blocklist; XSS risk if stored in
  localStorage. May be added later alongside sessions.
- **Starlette signed-cookie sessions**: no per-session revocation; payload readable.
- **fastapi-users / Cognito / Auth0**: production-grade but hide what we want to learn.
- **Roles and permissions in DB tables**: overkill for four fixed roles.
- **ContextVar for the current user**: hidden global, easy to forget in jobs and tests.

## Consequences
- One DB lookup per request for the session (cheap, indexed).
- React in phase 2 should share a site with the API so the cookie keeps working.
