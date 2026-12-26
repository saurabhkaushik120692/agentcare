"""Queries for the `patient_profiles` table."""

import re
from collections.abc import Sequence

from sqlalchemy import or_, select
from sqlalchemy.orm import contains_eager, joinedload

from app.models import PatientProfile, User
from app.repositories.base import BaseRepository

# Only what people type in phone numbers, with at least one digit that is not 0.
_LOOKS_LIKE_PHONE = re.compile(r"[0+()\-.\s]*[1-9][0-9+()\-.\s]*")


class PatientProfileRepository(BaseRepository[PatientProfile]):
    model = PatientProfile

    async def get_by_user_id(self, user_id: int) -> PatientProfile | None:
        return await self.db.scalar(select(PatientProfile).where(PatientProfile.user_id == user_id))

    async def get_with_user(self, patient_id: int) -> PatientProfile | None:
        query = (
            select(PatientProfile)
            .options(joinedload(PatientProfile.user))
            .where(PatientProfile.id == patient_id)
        )
        return await self.db.scalar(query)

    async def search(self, text: str, limit: int) -> Sequence[PatientProfile]:
        """Find patients, with their user loaded, by part of a name, email or phone.

        Something like "098765 43210" is a phone number. We store "+919876543210", so
        compare the digits only, without the leading 0 that is dialled inside a country.

        Anything else is words, and each must be somewhere in the name or the email:
        "nair meera" finds Meera Nair.
        """
        query = (
            select(PatientProfile)
            .join(PatientProfile.user)
            # The join above already fetches the user: fill profile.user from it.
            .options(contains_eager(PatientProfile.user))
            # The id settles ties, so the order is always the same.
            .order_by(User.full_name, PatientProfile.id)
            .limit(limit)
        )
        if _LOOKS_LIKE_PHONE.fullmatch(text):
            digits = re.sub(r"[^0-9]", "", text).lstrip("0")
            query = query.where(User.phone.contains(digits))
        else:
            for word in text.split():
                # icontains ignores case (ILIKE). autoescape: a typed % or _ means
                # itself, not "anything".
                query = query.where(
                    or_(
                        User.full_name.icontains(word, autoescape=True),
                        User.email.icontains(word, autoescape=True),
                    )
                )
        return (await self.db.scalars(query)).all()
