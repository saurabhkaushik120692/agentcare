"""Fill a development database with synthetic demo data.

    uv run python -m app.seed

Creates one user per role, all with the password in AGENTCARE_SEED_PASSWORD, so you
can sign in as each role, and a few departments with doctors who have free slots in the next two
weeks. Safe to run again: anything that already exists is left alone.

All data is made up. The emails use example.com, a domain reserved for examples, so
no email the app sends to them can reach a real person.
"""

import asyncio
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.logging_config import configure_logging
from app.core.security import PasswordHasher
from app.db.engine import make_engine, make_session_factory
from app.models import Department, Doctor, PatientProfile, Role, User
from app.repositories import (
    AppointmentSlotRepository,
    DepartmentRepository,
    DoctorRepository,
    PatientProfileRepository,
    UserRepository,
)
from app.schemas.appointment_slot import SlotSeriesForm
from app.services.appointment_slots import slot_times

MIN_SEED_PASSWORD_LENGTH = 12


@dataclass(frozen=True, slots=True)
class DemoUser:
    email: str
    full_name: str
    role: Role
    date_of_birth: date | None = None  # patients only


DEMO_USERS = (
    DemoUser("admin@example.com", "Avery Admin", Role.ADMIN),
    DemoUser("staff@example.com", "Sam Staff", Role.STAFF),
    DemoUser("doctor@example.com", "Dana Doctor", Role.DOCTOR),
    DemoUser("patient@example.com", "Pat Patient", Role.PATIENT, date(1985, 4, 12)),
)


@dataclass(frozen=True, slots=True)
class DemoDepartment:
    name: str
    description: str
    doctors: tuple[str, ...]


DEMO_DEPARTMENTS = (
    DemoDepartment(
        "General Medicine",
        "Fever, infections, check-ups, and anything that fits nowhere else",
        ("Dr. Asha Verma", "Dr. Imran Khan"),
    ),
    DemoDepartment("Cardiology", "Heart and blood pressure", ("Dr. Meera Nair", "Dr. Ravi Shah")),
    DemoDepartment("Orthopaedics", "Bones, joints and muscles", ("Dr. Kabir Rao",)),
    DemoDepartment("Dermatology", "Skin, hair and nails", ("Dr. Leela Das",)),
)


class SeedError(Exception):
    """The seed cannot run with these settings. The message says how to fix it."""


def seed_password(settings: Settings) -> str:
    """Return the demo password, or raise SeedError if seeding isn't allowed here."""
    if settings.app_env == "prod":
        # Demo accounts with a shared, known password must never exist in production.
        raise SeedError("Refusing to seed demo users when AGENTCARE_APP_ENV=prod.")
    if settings.seed_password is None:
        raise SeedError("Set AGENTCARE_SEED_PASSWORD in .env (see .env.example).")
    password = settings.seed_password.get_secret_value()
    if len(password) < MIN_SEED_PASSWORD_LENGTH:
        raise SeedError(
            f"AGENTCARE_SEED_PASSWORD must be at least {MIN_SEED_PASSWORD_LENGTH} characters."
        )
    return password


async def seed_users(db: AsyncSession, hasher: PasswordHasher, password: str) -> list[str]:
    """Create the demo users that don't exist yet. Return the emails created.

    An existing user is not touched, not even their password, so re-running the seed
    never undoes changes you made by hand. The one thing it adds to an existing patient
    is a missing profile, for databases seeded before profiles existed.
    """
    users = UserRepository(db)
    profiles = PatientProfileRepository(db)
    created: list[str] = []
    for demo in DEMO_USERS:
        user = await users.get_by_email(demo.email)
        if user is None:
            user = User(
                email=demo.email,
                full_name=demo.full_name,
                role=demo.role,
                password_hash=await hasher.hash(password),
            )
            users.add(user)
            await db.flush()  # INSERT now, so user.id is known below
            created.append(demo.email)
        if demo.date_of_birth is not None and await profiles.get_by_user_id(user.id) is None:
            profiles.add(PatientProfile(user_id=user.id, date_of_birth=demo.date_of_birth))
    await db.commit()
    return created


async def seed_departments(db: AsyncSession) -> list[str]:
    """Create the demo departments and doctors that don't exist yet. Return their names.

    Something you deactivated stays inactive. Something you renamed is created again,
    because the seed looks for it by name.
    """
    departments = DepartmentRepository(db)
    doctors = DoctorRepository(db)
    created: list[str] = []
    for demo in DEMO_DEPARTMENTS:
        department = await departments.get_by_name(demo.name)
        if department is None:
            department = Department(name=demo.name, description=demo.description)
            departments.add(department)
            await db.flush()  # INSERT now, so department.id is known below
            created.append(demo.name)
        for full_name in demo.doctors:
            if await doctors.get_by_name(department.id, full_name) is None:
                doctors.add(Doctor(full_name=full_name, department_id=department.id))
                created.append(full_name)
    await db.commit()
    return created


async def seed_slots(db: AsyncSession, zone: ZoneInfo) -> int:
    """Give the demo doctors slots for the next two weeks. Return how many were added.

    Only doctors without any upcoming slot get them, so one that you withdrew does not come
    back. When the slots have run out, run the seed again.
    """
    slots = AppointmentSlotRepository(db)
    today = datetime.now(zone).date()
    # From tomorrow, so that no slot has started yet, on Monday to Friday.
    mornings = SlotSeriesForm.model_validate(
        {
            "first_day": today + timedelta(days=1),
            "last_day": today + timedelta(days=14),
            "weekdays": [0, 1, 2, 3, 4],
            "from_time": "09:00",
            "to_time": "12:00",
            "minutes": 30,
        }
    )
    times = list(slot_times(mornings, zone))
    demo_names = {name for demo in DEMO_DEPARTMENTS for name in demo.doctors}
    now = datetime.now(UTC)
    added = 0
    for doctor in await DoctorRepository(db).list_all():
        if (
            doctor.full_name in demo_names
            and doctor.is_active
            and not await slots.list_open(doctor.id, now, now + timedelta(days=365))
        ):
            added += await slots.add_free(doctor.id, times)
    await db.commit()
    return added


async def main() -> None:
    settings = get_settings()
    configure_logging(settings)
    password = seed_password(settings)

    engine = make_engine(settings)
    try:
        async with make_session_factory(engine)() as db:
            created = await seed_users(db, PasswordHasher(), password)
            created_departments = await seed_departments(db)
            added_slots = await seed_slots(db, settings.clinic_time_zone)
    finally:
        await engine.dispose()

    for demo in DEMO_USERS:
        status = "created" if demo.email in created else "already there"
        print(f"{demo.role:<8} {demo.email:<22} {status}")
    print(f"Departments and doctors created: {', '.join(created_departments) or 'none'}")
    print(f"Appointment slots added: {added_slots}")
    print("Sign in at http://localhost:8000/login with AGENTCARE_SEED_PASSWORD.")


if __name__ == "__main__":
    # `python -m app.seed` runs this file as __main__. A SeedError is a setup mistake,
    # not a crash: show its message alone and exit with status 1, without a traceback.
    try:
        asyncio.run(main())
    except SeedError as exc:
        raise SystemExit(f"Seed failed: {exc}") from None
