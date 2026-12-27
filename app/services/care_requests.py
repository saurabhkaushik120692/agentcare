"""Submitting care requests, and following them as a patient."""

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import Actor, RequestContext
from app.core.errors import NotFound, TooManyOpenRequests
from app.core.permissions import Perm
from app.models import (
    FINAL_STATUSES,
    CareRequest,
    EscalationReason,
    Move,
    PatientProfile,
    WorkflowRun,
)
from app.repositories import (
    CareRequestRepository,
    EscalationRepository,
    PatientProfileRepository,
    UserRepository,
    WorkflowRunRepository,
)
from app.schemas.care_request import CareRequestForm, MyRequest, MyRequestDetail
from app.services import workflow
from app.workflow.rules import RunState
from app.workflow.safety import sounds_like_emergency
from app.workflow.wording import patient_status

logger = logging.getLogger(__name__)

MAX_OPEN_REQUESTS = 5


def summarize(run: WorkflowRun) -> MyRequest:
    care_request = run.care_request
    return MyRequest(
        id=care_request.id,
        description=care_request.description,
        created_at=care_request.created_at,
        status_text=patient_status(RunState(run.current_step, run.status), care_request.intent),
    )


class CareRequestService:
    def __init__(self, db: AsyncSession, ctx: RequestContext) -> None:
        self.db = db
        self.ctx = ctx
        self.requests = CareRequestRepository(db)
        self.profiles = PatientProfileRepository(db)
        self.users = UserRepository(db)
        self.runs = WorkflowRunRepository(db)
        self.escalations = EscalationRepository(db)

    async def submit(self, form: CareRequestForm) -> int:
        """Save the signed-in patient's request and return its id.

        If the same text is already in one of their open requests, that one's id is
        returned and nothing is saved. Raises TooManyOpenRequests.
        """
        actor = self.ctx.require(Perm.SUBMIT_CARE_REQUEST)
        # One submit at a time per patient. A double click sends the form twice: the second
        # one waits here, and then finds the request that the first one saved.
        await self.users.lock(actor.user_id)
        profile = await self.profiles.get_by_user_id(actor.user_id)
        if profile is None:
            raise NotFound("We could not find your patient record. Please contact us.")
        return await self._save(profile, form, actor, limit=MAX_OPEN_REQUESTS)

    async def submit_for(self, patient_id: int, form: CareRequestForm) -> int:
        """The same for staff, who write down what a patient says at the desk or by phone.

        Without the limit, which is there to stop floods. Raises NotFound.
        """
        actor = self.ctx.require(Perm.MANAGE_CARE_REQUESTS)
        profile = await self.profiles.get(patient_id)
        if profile is None:
            raise NotFound("We could not find this patient.")
        # The patient's row, not the staff member's, so that it is the same lock as above.
        await self.users.lock(profile.user_id)
        return await self._save(profile, form, actor, limit=None)

    async def _save(
        self, profile: PatientProfile, form: CareRequestForm, actor: Actor, *, limit: int | None
    ) -> int:
        """The part that is the same for everyone. The patient's user row must be locked."""
        open_requests = await self.requests.list_open(profile.id)
        for existing in open_requests:
            if existing.description == form.description:
                return existing.id

        emergency = sounds_like_emergency(form.description)
        # The limit keeps the staff's queue usable. It must never turn away an emergency.
        if limit is not None and len(open_requests) >= limit and not emergency:
            raise TooManyOpenRequests()

        care_request = CareRequest(
            patient_id=profile.id,
            submitted_by_user_id=actor.user_id,
            description=form.description,
        )
        self.requests.add(care_request)
        run = await workflow.start_run(self.db, self.ctx, care_request)
        if emergency:
            # The app does this, so the history must not name whoever submitted it.
            app_ctx = RequestContext(actor=None, request_id=self.ctx.request_id)
            await workflow.escalate(
                self.db, app_ctx, run, EscalationReason.EMERGENCY_PHRASE, seen_version=None
            )
        await self.db.commit()
        logger.info(
            "care request submitted",
            extra={"care_request_id": care_request.id, "escalated": emergency},
        )
        return care_request.id

    async def list_mine(self) -> list[MyRequest]:
        """The signed-in patient's requests, the newest first."""
        actor = self.ctx.require(Perm.SUBMIT_CARE_REQUEST)
        return [summarize(run) for run in await self.runs.list_latest_for_user(actor.user_id)]

    async def get_mine(self, request_id: int) -> MyRequestDetail:
        """Raises NotFound, also if the request is somebody else's."""
        actor = self.ctx.require(Perm.SUBMIT_CARE_REQUEST)
        run = await self._load_mine(request_id)
        department = run.care_request.department
        escalation = await self.escalations.get_open(run.id)
        return MyRequestDetail(
            **summarize(run).model_dump(),
            department_name=department.name if department else None,
            is_open=run.status not in FINAL_STATUSES,
            is_emergency=escalation is not None
            and escalation.reason is EscalationReason.EMERGENCY_PHRASE,
            by_staff=run.care_request.submitted_by_user_id != actor.user_id,
            cancel_reason=run.cancel_reason,
        )

    async def cancel_mine(self, request_id: int) -> None:
        """Raises NotFound, InvalidMove if it is over already, or AlreadyChanged.

        Also allowed for a possible emergency that nobody has looked at yet (ADR 0014).
        """
        run = await self._load_mine(request_id)
        # No version: the patient wants to cancel, whatever staff did a minute ago.
        await workflow.transition(self.db, self.ctx, run, Move.CANCEL, seen_version=None)
        await self.db.commit()

    async def _load_mine(self, request_id: int) -> WorkflowRun:
        actor = self.ctx.require(Perm.SUBMIT_CARE_REQUEST)
        run = await self.runs.get_latest_for_user(request_id, actor.user_id)
        if run is None:
            raise NotFound("We could not find this request.")
        return run
