"""Email helpers for tests."""

from app.core.errors import ExternalServiceError
from app.integrations.email import OutgoingEmail


class FakeEmailSender:
    """An EmailSender that keeps emails in a list instead of sending them.

    Tests read `sent` to see what would have gone out. Set `failing = True` to act like
    a mail server that is down.
    """

    def __init__(self) -> None:
        self.sent: list[OutgoingEmail] = []
        self.failing = False

    async def send(self, email: OutgoingEmail) -> None:
        if self.failing:
            raise ExternalServiceError("The email could not be sent.")
        self.sent.append(email)
