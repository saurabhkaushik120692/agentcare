# ADR 0001: Use FastAPI as the backend framework

- Status: Accepted
- Date: 2026-12-05

## Context
AgentCare needs a Python backend that serves HTML pages now, a JSON API for a
React frontend later, and slow LLM/agent calls in phase 2. Role checks must be
enforced on the server. The developer is learning, so the layering
(route → service → repository → database) should stay explicit.

## Decision
Use FastAPI. Business logic lives in plain service modules that never import FastAPI.

## Why
- Async-native, which suits phase 2 LLM calls.
- Pydantic models validate input and can later double as agent tool schemas.
- `Depends()` gives clean, server-side RBAC and dependency injection.
- Does not impose a structure, so our layers stay visible.

## Alternatives considered
- **Django**: batteries included (ORM, admin, auth). Rejected because its
  conventions hide the layering we want to learn, and its async support is partial.
- **Flask**: simple, but validation, DI and async would be hand-built.
- **Streamlit only**: mixes UI and logic, which makes backend RBAC and agent seams hard.

## Consequences
- We build sessions, admin screens and migrations ourselves (more learning, more work).
- Switching frameworks later only means rewriting the thin route layer.
