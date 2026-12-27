"""What an admin fills in to add slots, and what the service hands back."""

from collections.abc import Iterator
from datetime import date, datetime, time, timedelta
from typing import Annotated

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
)

from app.schemas.doctor import DoctorView

SLOT_MINUTES = (10, 15, 20, 30, 45, 60)
# Slots can only be withdrawn one by one, so a typing mistake shouldn't make years of them.
MAX_DAYS = 92


def _clock_time(value: time) -> time:
    # Pydantic also reads "09:00Z". The time zone is always the clinic's.
    if value.tzinfo is not None:
        raise ValueError("Enter a time.")
    return value


def _slot_length(value: object) -> object:
    if str(value) not in [str(minutes) for minutes in SLOT_MINUTES]:
        raise ValueError("Choose a length.")
    return value


ClockTime = Annotated[time, AfterValidator(_clock_time)]


class SlotSeriesForm(BaseModel):
    """Many slots at once: "Monday to Friday, 9:00 to 13:00, every 30 minutes"."""

    model_config = ConfigDict(frozen=True)

    # The order matters. Pydantic checks the fields from top to bottom, and each check
    # below can only look at the fields above it (info.data).
    first_day: date
    last_day: date
    weekdays: frozenset[Annotated[int, Field(ge=0, le=6)]]  # Monday is 0, as in Python
    from_time: ClockTime
    to_time: ClockTime
    minutes: Annotated[int, BeforeValidator(_slot_length)]

    # info.data holds only the fields that were fine, so a wrong first_day gives one
    # message and not a second one here.
    @field_validator("last_day")
    @classmethod
    def _after_first_day(cls, value: date, info: ValidationInfo) -> date:
        if "first_day" in info.data:
            days = (value - info.data["first_day"]).days + 1
            if days < 1:
                raise ValueError("The last day must not be before the first day.")
            if days > MAX_DAYS:
                raise ValueError(f"Add at most {MAX_DAYS} days at a time.")
        return value

    @field_validator("weekdays")
    @classmethod
    def _in_the_period(cls, value: frozenset[int], info: ValidationInfo) -> frozenset[int]:
        if not value:
            raise ValueError("Choose at least one weekday.")
        if "first_day" in info.data and "last_day" in info.data:
            days = _days(info.data["first_day"], info.data["last_day"])
            if not any(day.weekday() in value for day in days):
                raise ValueError("None of these weekdays is between the first and last day.")
        return value

    @field_validator("to_time")
    @classmethod
    def _after_from_time(cls, value: time, info: ValidationInfo) -> time:
        if "from_time" in info.data and value <= info.data["from_time"]:
            raise ValueError("This must be later than the start.")
        return value

    @field_validator("minutes")
    @classmethod
    def _fits_in_the_hours(cls, value: int, info: ValidationInfo) -> int:
        if "from_time" in info.data and "to_time" in info.data:
            # Two times can't be subtracted, two moments can. Any day will do.
            start, end = (
                datetime.combine(date.min, info.data[field]) for field in ("from_time", "to_time")
            )
            if end - start < timedelta(minutes=value):
                raise ValueError("One slot does not fit between the start and the end.")
        return value

    def days(self) -> Iterator[date]:
        """The days that get slots."""
        for day in _days(self.first_day, self.last_day):
            if day.weekday() in self.weekdays:
                yield day


def _days(first: date, last: date) -> Iterator[date]:
    for number in range((last - first).days + 1):
        yield first + timedelta(days=number)


class SeriesResult(BaseModel):
    """How many slots were added. The skipped ones overlap another slot or have started."""

    model_config = ConfigDict(frozen=True)

    added: int
    skipped: int


class SlotView(BaseModel):
    """An open slot. Its times are already in the clinic's time zone, ready to show."""

    model_config = ConfigDict(frozen=True)

    id: int
    starts_at: datetime
    ends_at: datetime
    has_started: bool


class SlotDay(BaseModel):
    model_config = ConfigDict(frozen=True)

    day: date
    slots: list[SlotView]


class SlotWeek(BaseModel):
    """One doctor's slots from Monday to Sunday."""

    model_config = ConfigDict(frozen=True)

    doctor: DoctorView
    days: list[SlotDay]
