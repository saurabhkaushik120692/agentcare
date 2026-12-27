"""Submitting a care request, for patients."""

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import RequestContext
from app.core.errors import NotFound, TooManyOpenRequests
from app.core.permissions import Perm
from app.models import CareRequest, EscalationReason
from app.repositories import CareRequestRepository, PatientProfileRepository, UserRepository
from app.schemas.care_request import CareRequestForm
from app.services import workflow
from app.workflow.safety import sounds_like_emergency

logger = logging.getLogger(__name__)

MAX_OPEN_REQUESTS = 5


class CareRequestService:
    def __init__(self, db: AsyncSession, ctx: RequestContext) -> None:
        self.db = db
        self.ctx = ctx
        self.requests = CareRequestRepository(db)
        self.profiles = PatientProfileRepository(db)
        self.users = UserRepository(db)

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

        open_requests = await self.requests.list_open(profile.id)
        for existing in open_requests:
            if existing.description == form.description:
                return existing.id

        emergency = sounds_like_emergency(form.description)
        # The limit keeps the staff's queue usable. It must never turn away an emergency.
        if len(open_requests) >= MAX_OPEN_REQUESTS and not emergency:
            raise TooManyOpenRequests()

        care_request = CareRequest(
            patient_id=profile.id,
            submitted_by_user_id=actor.user_id,
            description=form.description,
        )
        self.requests.add(care_request)
        run = await workflow.start_run(self.db, self.ctx, care_request)
        if emergency:
            # The app does this, not the patient, so the history must not name them.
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
