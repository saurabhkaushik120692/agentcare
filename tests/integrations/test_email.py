"""Tests for SmtpEmailSender, against a real SMTP server running inside the test."""

import socket
from collections.abc import Iterator
from email import message_from_bytes, policy
from email.message import EmailMessage

import pytest
from aiosmtpd.controller import Controller
from aiosmtpd.smtp import SMTP, Envelope, Session
from pydantic import SecretStr

from app.core.config import Settings
from app.core.errors import ExternalServiceError
from app.integrations.email import EmailSender, OutgoingEmail, SmtpEmailSender
from tests.support.email import FakeEmailSender

pytestmark = pytest.mark.anyio

EMAIL = OutgoingEmail(to="ana@example.com", subject="Hello", text="Welcome, Zoë.")


class Inbox:
    """The test server's handler: keeps every email the server accepts."""

    def __init__(self) -> None:
        self.envelopes: list[Envelope] = []
        self.refuse_with: str | None = None

    # aiosmtpd finds this method by its name, one per SMTP command (here, DATA).
    async def handle_DATA(  # noqa: N802
        self, server: SMTP, session: Session, envelope: Envelope
    ) -> str:
        if self.refuse_with is not None:
            return self.refuse_with
        self.envelopes.append(envelope)
        return "250 OK"

    def only_message(self) -> EmailMessage:
        """The one email received, parsed. Fails if there isn't exactly one."""
        [envelope] = self.envelopes
        assert isinstance(envelope.content, bytes)
        return message_from_bytes(envelope.content, policy=policy.default)


def free_port() -> int:
    """Ask the operating system for a port nobody is using."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


@pytest.fixture
def inbox() -> Inbox:
    return Inbox()


@pytest.fixture
def smtp_port(inbox: Inbox) -> Iterator[int]:
    """A running SMTP server that delivers to `inbox`. Gives the test its port."""
    controller = Controller(inbox, hostname="127.0.0.1", port=free_port())
    controller.start()  # runs in its own thread, so it doesn't block the test
    yield controller.port
    controller.stop()


def smtp_settings(port: int, **changes: object) -> Settings:
    """Settings for the test server. Every email setting is given, so .env can't change it."""
    values: dict[str, object] = {
        "db_password": SecretStr("unused"),
        "smtp_host": "127.0.0.1",
        "smtp_port": port,
        "smtp_security": "none",
        "smtp_username": None,
        "smtp_password": None,
        "email_from_name": "AgentCare",
        "email_from_address": "no-reply@example.com",
    }
    return Settings.model_validate(values | changes)


async def test_sends_the_email(inbox: Inbox, smtp_port: int) -> None:
    await SmtpEmailSender(smtp_settings(smtp_port)).send(EMAIL)

    message = inbox.only_message()
    assert message["From"] == "AgentCare <no-reply@example.com>"
    assert message["To"] == "ana@example.com"
    assert message["Subject"] == "Hello"
    # strip(): an email body always travels with a line break at its end.
    assert message.get_content().strip() == "Welcome, Zoë."
    assert message["Date"] is not None
    assert message["Message-ID"].endswith("@example.com>")
    assert inbox.envelopes[0].rcpt_tos == ["ana@example.com"]


async def test_server_down_becomes_our_own_error() -> None:
    sender = SmtpEmailSender(smtp_settings(free_port()))

    with pytest.raises(ExternalServiceError) as caught:
        await sender.send(EMAIL)

    assert caught.value.__cause__ is not None


async def test_refused_email_becomes_our_own_error(inbox: Inbox, smtp_port: int) -> None:
    inbox.refuse_with = "550 ana@example.com is blocked"

    with pytest.raises(ExternalServiceError) as caught:
        await SmtpEmailSender(smtp_settings(smtp_port)).send(EMAIL)

    # The server's reply names the patient, so it must not be in our message.
    assert "ana@example.com" not in caught.value.message


async def test_never_sends_unencrypted_when_encryption_is_required(
    inbox: Inbox, smtp_port: int
) -> None:
    # The test server doesn't offer STARTTLS, like a server set up wrongly.
    sender = SmtpEmailSender(smtp_settings(smtp_port, smtp_security="starttls"))

    with pytest.raises(ExternalServiceError):
        await sender.send(EMAIL)

    assert inbox.envelopes == []


@pytest.mark.parametrize(
    "to", ["ana@example.com, eve@example.com", "ana@example.com\r\nBcc: eve@example.com"]
)
async def test_refuses_anything_but_one_address(inbox: Inbox, smtp_port: int, to: str) -> None:
    email = OutgoingEmail(to=to, subject="Hello", text="Hi")

    with pytest.raises(ValueError):
        await SmtpEmailSender(smtp_settings(smtp_port)).send(email)

    assert inbox.envelopes == []


async def test_fake_sender_records_emails_and_can_fail() -> None:
    fake = FakeEmailSender()
    sender: EmailSender = fake  # Pyright checks here that the fake has the right shape

    await sender.send(EMAIL)
    fake.failing = True
    with pytest.raises(ExternalServiceError):
        await sender.send(EMAIL)

    assert fake.sent == [EMAIL]
