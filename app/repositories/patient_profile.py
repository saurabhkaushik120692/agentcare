"""Queries for the `patient_profiles` table."""

from sqlalchemy import select

from app.models import PatientProfile
from app.repositories.base import BaseRepository


class PatientProfileRepository(BaseRepository[PatientProfile]):
    model = PatientProfile

    async def get_by_user_id(self, user_id: int) -> PatientProfile | None:
        return await self.db.scalar(select(PatientProfile).where(PatientProfile.user_id == user_id))
