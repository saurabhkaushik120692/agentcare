"""Finding and showing patients, for staff. Nothing here changes anything."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import RequestContext
from app.core.errors import NotFound
from app.core.permissions import Perm
from app.models import EmailKind, PatientProfile, User
from app.repositories import EmailOutboxRepository, PatientProfileRepository
from app.schemas.patient import (
    AccountStatus,
    ActivationEmail,
    PatientDetail,
    PatientSearchResult,
    PatientSummary,
)

SEARCH_LIMIT = 20
# One letter would match nearly everyone.
SEARCH_MIN_LENGTH = 2


def account_status(user: User) -> AccountStatus:
    if not user.is_active:
        return AccountStatus.DEACTIVATED
    if user.password_hash is None:
        return AccountStatus.NOT_ACTIVATED
    return AccountStatus.ACTIVE


def summarize(profile: PatientProfile) -> PatientSummary:
    user = profile.user
    return PatientSummary(
        id=profile.id,
        full_name=user.full_name,
        email=user.email,
        phone=user.phone,
        date_of_birth=profile.date_of_birth,
        status=account_status(user),
    )


class PatientService:
    def __init__(self, db: AsyncSession, ctx: RequestContext) -> None:
        self.ctx = ctx
        self.profiles = PatientProfileRepository(db)
        self.outbox = EmailOutboxRepository(db)

    async def search(self, text: str) -> PatientSearchResult:
        """Find patients by part of their name, email or phone number.

        Fewer than SEARCH_MIN_LENGTH characters finds nobody.
        """
        self.ctx.require(Perm.REGISTER_PATIENTS)
        # Postgres can't store the character NUL, and refuses a query that contains it.
        text = text.replace("\0", "").strip()
        if len(text) < SEARCH_MIN_LENGTH:
            return PatientSearchResult(patients=[], has_more=False)
        # Ask for one more than we show: if it comes back, there are more.
        found = await self.profiles.search(text, limit=SEARCH_LIMIT + 1)
        return PatientSearchResult(
            patients=[summarize(profile) for profile in found[:SEARCH_LIMIT]],
            has_more=len(found) > SEARCH_LIMIT,
        )

    async def get(self, patient_id: int) -> PatientDetail:
        """Everything the patient's page shows. Raises NotFound."""
        self.ctx.require(Perm.REGISTER_PATIENTS)
        profile = await self.profiles.get_with_user(patient_id)
        if profile is None:
            raise NotFound("We could not find this patient.")
        summary = summarize(profile)

        email = None
        if summary.status is AccountStatus.NOT_ACTIVATED:
            row = await self.outbox.latest(profile.user_id, EmailKind.ACTIVATION)
            if row is not None:
                email = ActivationEmail(
                    status=row.status,
                    has_failed_before=row.last_error is not None,
                    requested_at=row.created_at,
                    sent_at=row.sent_at,
                )
        # ** passes the summary's fields on as keyword arguments.
        return PatientDetail(
            **summary.model_dump(),
            registered_by_staff=profile.registered_by_user_id is not None,
            activation_email=email,
        )
