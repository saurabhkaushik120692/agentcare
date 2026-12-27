"""Tests for the WorkflowRun and WorkflowStep models against the real test database."""

import pytest
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.exc import StaleDataError

from app.models import (
    FINAL_STATUSES,
    CareRequest,
    Move,
    RunStatus,
    Step,
    WorkflowRun,
    WorkflowStep,
)
from tests.support.factories import make_care_request, make_profile, make_run, make_user

pytestmark = pytest.mark.anyio

OPEN_STATUSES = [status for status in RunStatus if status not in FINAL_STATUSES]


@pytest.fixture
def care_request() -> CareRequest:
    return make_care_request(make_profile(make_user()))


@pytest.mark.parametrize("status", OPEN_STATUSES)
async def test_a_request_has_at_most_one_open_run(
    db_session: AsyncSession, care_request: CareRequest, status: RunStatus
) -> None:
    db_session.add(make_run(care_request, status=status))
    await db_session.flush()

    db_session.add(make_run(care_request))
    with pytest.raises(IntegrityError, match="uq_workflow_runs_open_care_request_id"):
        await db_session.flush()


async def test_finished_runs_do_not_count(
    db_session: AsyncSession, care_request: CareRequest
) -> None:
    db_session.add_all(make_run(care_request, status=status) for status in FINAL_STATUSES)
    db_session.add(make_run(care_request))
    await db_session.flush()


async def test_every_change_raises_the_version(
    db_session: AsyncSession, care_request: CareRequest
) -> None:
    run = make_run(care_request)
    db_session.add(run)
    await db_session.flush()
    assert run.version == 1

    run.status = RunStatus.ESCALATED
    await db_session.flush()

    assert run.version == 2


async def test_a_change_based_on_old_data_is_refused(
    db_session: AsyncSession, care_request: CareRequest
) -> None:
    run = make_run(care_request)
    db_session.add(run)
    await db_session.flush()
    # Someone else changes the row. synchronize_session=False: `run` doesn't hear of it.
    await db_session.execute(
        update(WorkflowRun)
        .values(status=RunStatus.CANCELLED, version=WorkflowRun.version + 1)
        .execution_options(synchronize_session=False)
    )

    run.current_step = Step.SCHEDULING
    with pytest.raises(StaleDataError):
        await db_session.flush()


async def test_a_step_can_be_made_by_the_app_itself(
    db_session: AsyncSession, care_request: CareRequest
) -> None:
    step = WorkflowStep(run=make_run(care_request), step=Step.TRIAGE, move=Move.ESCALATE)
    db_session.add(step)
    await db_session.flush()

    assert step.actor_user_id is None
    assert step.output == {}
