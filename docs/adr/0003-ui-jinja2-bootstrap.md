# ADR 0003: Server-rendered Jinja2 UI with Bootstrap 5

- Status: Accepted
- Date: 2026-12-05

## Context
The spec requires a real UI wired to the backend (Swagger alone does not count).
Phase 1 has two weeks. The developer wants to learn Jinja2 and build admin screens by
hand, and plans a separate React frontend in phase 2.

## Decision
- FastAPI renders **Jinja2** templates; styling with **Bootstrap 5** from a CDN.
- One GET endpoint renders each page; each form/action posts to its own endpoint and
  redirects back (Post/Redirect/Get).
- **HTMX** is optional in week 2 for partial updates on a few screens.
- Routes are grouped by audience: `auth`, `patient`, `staff`, `admin`.
- Services return Pydantic DTOs and never know about HTML, so a JSON API for React can
  be added later on top of the same services.

## Why
- Pages are built from real service calls, so they cannot be "faked".
- One app, one session cookie, RBAC checked before any HTML is built.
- Teaches web fundamentals: forms, PRG, flash messages, CSRF, auto-escaping (XSS).
- No JavaScript build step.

## Alternatives considered
- **Streamlit / Gradio**: separate app and session model; easy to bypass backend RBAC.
- **React SPA now**: new toolchain, token auth, CORS, every feature built twice. Deferred to phase 2.
- **sqladmin (auto admin)**: fast, but skips the admin-screen learning. Kept as a fallback.
- **Pico.css**: simpler, but lacks tables, badges and alerts needed by admin screens.

## Consequences
- In phase 2 a new ADR will supersede this one when the UI moves to React.
- Only the thin route layer changes when that happens.
