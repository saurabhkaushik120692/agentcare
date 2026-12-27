"""Tests for the Escalation model against the real test database."""

from datetime import UTC, datetime

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import WorkflowRun
from tests.support.factories import (
    make_care_request,
    make_escalation,
    make_profile,
    make_run,
    make_user,
)

pytestmark = pytest.mark.anyio


@pytest.fixture
async def run(db_session: AsyncSession) -> WorkflowRun:
    run = make_run(make_care_request(make_profile(make_user())))
    db_session.add(run)
    await db_session.flush()
    return run


async def test_a_run_has_at_most_one_open_escalation(
    db_session: AsyncSession, run: WorkflowRun
) -> None:
    user_id = run.care_request.submitted_by_user_id
    resolved = {"resolved_at": datetime.now(UTC), "resolved_by_user_id": user_id}
    db_session.add_all([make_escalation(run, **resolved), make_escalation(run, **resolved)])
    db_session.add(make_escalation(run))
    await db_session.flush()

    db_session.add(make_escalation(run))
    with pytest.raises(IntegrityError, match="uq_escalations_open_run_id"):
        await db_session.flush()


async def test_a_resolved_escalation_says_who_resolved_it(
    db_session: AsyncSession, run: WorkflowRun
) -> None:
    db_session.add(make_escalation(run, resolved_at=datetime.now(UTC)))

    with pytest.raises(IntegrityError, match="ck_escalations_resolved_by_someone"):
        await db_session.flush()
