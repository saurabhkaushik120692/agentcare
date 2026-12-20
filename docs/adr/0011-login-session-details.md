# ADR 0011: Login, session and CSRF details

- Status: Accepted
- Date: 2026-12-20

## Context
ADR 0004 chose server-side sessions, Argon2, a CSRF synchronizer token and
permission-based RBAC. Building login and logout needed decisions it left open:
session lifetimes, CSRF on the login form (which has no session yet), what a failed
login reveals, and how demo users are created. This ADR records them. It refines
ADR 0004 and does not replace any part of it.

## Decision
1. **Session lifetime**: absolute 12 hours from login (`AGENTCARE_SESSION_LIFETIME`)
   and an idle timeout of 30 minutes (`AGENTCARE_SESSION_IDLE_TIMEOUT`). `last_seen_at`
   is written at most once a minute. An ended session is deleted when next used.
2. **Tokens**: `secrets.token_urlsafe(32)` for session cookies, CSRF tokens and emailed
   links. The database stores SHA-256 of a token, never the token. Tokens are compared
   with `secrets.compare_digest`.
3. **Cookie** `agentcare_session`: `HttpOnly`, `SameSite=Lax`, `Path=/`, `Max-Age` = the
   absolute lifetime, `Secure` from `AGENTCARE_COOKIE_SECURE` (default true; false only
   for local plain-HTTP runs).
4. **Login CSRF**: a double-submit cookie. `GET /login` sets `agentcare_login_csrf`
   (`Path=/login`, one hour) and puts the same value in the form; `POST /login`
   requires them to match. Signed-in forms use the session's synchronizer token, sent
   as the `csrf_token` field or the `X-CSRF-Token` header.
5. **Failed login**: one message for every cause (unknown email, wrong password, no
   password set, deactivated). The full Argon2 check always runs, against a dummy hash
   when there is no stored one, so timing reveals nothing. The log records the cause
   and user id only.
6. **Brute force**: no throttling in the app for now; failures are logged. Production
   relies on nginx `limit_req`. Per-account and per-IP throttling may come later.
7. **Redirects**: anonymous browsers get `303 /login?next=<path>`; JSON clients get 401.
   `next` is accepted only as a path on this site (not `//host` or `/\host`).
   Logout is a POST with the CSRF token, never a GET.
8. **Landing page**: one home page (`/`) for every role for now.
9. **Demo users**: `python -m app.seed` creates one user per role at `example.com` with
   `AGENTCARE_SEED_PASSWORD`. It is idempotent and refuses to run when
   `AGENTCARE_APP_ENV=prod`.

## Why
- 12 hours covers a working shift; 30 minutes idle limits damage on shared
  front-desk PCs.
- A random 256-bit token cannot be guessed, so a fast hash is enough and keeps the
  per-request lookup indexed; slow hashing is only needed for human passwords.
- Without login CSRF, another site could sign a user into the attacker's account.
- One failure message stops attackers from finding out which emails have accounts.
- An open `next` would let a link send users to another site right after signing in.

## Alternatives considered
- **No idle timeout, or sliding expiry forever**: a stolen or forgotten session lives
  as long as it is used.
- **Relying on SameSite alone for login CSRF**: older browsers and same-site
  subdomains are not covered.
- **A CSRF library (e.g. starlette-csrf)**: hides the mechanism this project is
  meant to teach.
- **A failed-attempts counter now**: deferred to keep phase 1 small; nginx limits
  cover the worst case.
- **A create-user command instead of a seed**: the seed grows into the synthetic
  data set the spec requires.

## Consequences
- Each signed-in request costs one indexed query, plus at most one UPDATE a minute.
- Local `.env` must set `AGENTCARE_COOKIE_SECURE=false`; tests set it explicitly.
- Expired sessions that are never used again stay in the table until a cleanup job
  (planned with the worker) deletes them.
