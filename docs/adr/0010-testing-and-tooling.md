# ADR 0010: Testing and tooling

- Status: Accepted
- Date: 2026-12-06

## Decision
### Tooling
- **Python 3.13**, installed and managed by **uv**.
- **uv** for dependencies, virtual environment and `uv.lock`; all config in `pyproject.toml`.
- **Ruff** for linting and formatting; **Pyright** for type checking (same engine as VS Code).
- **pre-commit** runs Ruff before each commit.
- **GitHub Actions** runs lint, type check and tests against Postgres on every push.

### Testing
- **pytest** with the **anyio** plugin for async tests.
- Three layers:
  1. Unit: state machine, permission mapping, safety screen, missing-documents logic.
  2. Integration: services + real Postgres (booking, concurrent double-booking,
     ownership, audit and outbox rows).
  3. HTTP: full app via `httpx.AsyncClient` (login, CSRF rejection, RBAC refusals).
- Optional later: one Playwright browser test of the demo flow.
- Real Postgres via **testcontainers**; each test runs in a transaction rolled back at the
  end (savepoint mode, so service commits are safe).
- Fakes over mocks (`FakeEmailSender`); **time-machine** for time-based logic;
  small factory functions for test data; `pytest-cov` focused on `services/` and `workflow/`.
- Tests are written alongside each small step; the state machine is built test-first (TDD).

## Why
- Postgres-only features (partial indexes, JSONB, SKIP LOCKED) must be tested on Postgres.
- HTTP tests prove backend RBAC, which the spec scores.
- Fakes stay valid through refactors, unlike patched mocks.

## Alternatives considered
- pip + requirements.txt; Poetry.
- flake8 + black + isort; mypy.
- SQLite for tests; `unittest.mock` patching; chasing 100% coverage.

## Consequences
- Docker must be running for integration tests (Docker Desktop locally, built into CI).
