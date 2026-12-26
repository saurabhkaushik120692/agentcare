"""The background worker: a second process next to the web app (ADR 0008).

    uv run python -m app.workers.main

It uses the same code, settings and database as the web app, but serves no pages. Later
steps add more jobs here (reminders, cleanup).
"""

import asyncio
import logging
import signal
import uuid
from contextlib import suppress
from datetime import UTC, datetime
from types import FrameType

# APScheduler 3 has no type information, so Pyright can't check the calls to it. The
# "pyright: ignore" comments stay in this file; no other module touches the scheduler.
from apscheduler.schedulers.asyncio import (  # pyright: ignore[reportMissingTypeStubs]
    AsyncIOScheduler,
)
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.logging_config import configure_logging, request_id_var
from app.db.engine import make_engine, make_session_factory
from app.integrations.email import EmailSender, SmtpEmailSender
from app.services.email_delivery import EmailDeliveryService

logger = logging.getLogger(__name__)

# Someone who just signed up is waiting for their email, so look often. A look that finds
# nothing is one small indexed query.
EMAIL_POLL_SECONDS = 5


async def send_due_emails(
    session_factory: async_sessionmaker[AsyncSession], sender: EmailSender, settings: Settings
) -> None:
    """Send every email that is due now, then return."""
    # Gives the log lines of one run a shared ID, as the middleware does for a request.
    request_id_var.set(uuid.uuid4().hex)
    while True:
        # A fresh session per email, so nothing carries over from one to the next.
        async with session_factory() as db:
            if not await EmailDeliveryService(db, sender, settings).send_next():
                return


async def run(settings: Settings, stop: asyncio.Event) -> None:
    """Run the jobs on their schedules until `stop` is set."""
    engine = make_engine(settings)
    scheduler = AsyncIOScheduler(timezone=UTC)
    # If a run takes longer than the interval, APScheduler skips the next start rather
    # than running two at once (max_instances is 1 by default).
    scheduler.add_job(  # pyright: ignore[reportUnknownMemberType]
        send_due_emails,
        "interval",
        seconds=EMAIL_POLL_SECONDS,
        args=[make_session_factory(engine), SmtpEmailSender(settings), settings],
        next_run_time=datetime.now(UTC),  # start now, not after the first interval
    )
    scheduler.start()
    logger.info("worker started")
    try:
        await stop.wait()
    finally:
        # An email being sent right now is cut off. It stays pending in the outbox, so it
        # is sent after the next start.
        scheduler.shutdown()
        await engine.dispose()
        logger.info("worker stopped")


async def main() -> None:
    settings = get_settings()
    configure_logging(settings)
    # APScheduler logs two lines for every run, which is one every few seconds. Keep only
    # its errors, such as a job that raised.
    logging.getLogger("apscheduler").setLevel(logging.ERROR)

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()

    # `docker stop` sends SIGTERM. A signal can arrive in the middle of any line of code,
    # so the handler only asks the event loop to set the flag when it is safe.
    def request_stop(signum: int, frame: FrameType | None) -> None:
        loop.call_soon_threadsafe(stop.set)

    signal.signal(signal.SIGTERM, request_stop)
    await run(settings, stop)


if __name__ == "__main__":
    # Ctrl+C in a terminal ends here, after run() has cleaned up. No traceback needed.
    with suppress(KeyboardInterrupt):
        asyncio.run(main())
