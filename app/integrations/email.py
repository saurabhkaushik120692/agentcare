"""Sending email (ADR 0009).

The rest of the app depends only on `EmailSender`: "something with an async send()".
Which one it gets is decided where the app is put together: `SmtpEmailSender` in real
runs, `FakeEmailSender` (tests/support/email.py) in tests. Mailpit locally and Amazon
SES in production both speak SMTP, so changing provider is a change in .env, not here.
"""

from dataclasses import dataclass
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import localtime, make_msgid
from typing import Protocol

import aiosmtplib

from app.core.config import Settings
from app.core.errors import ExternalServiceError

# How long to wait for the mail server at each step. The library's default is 60
# seconds, which would let one dead server hold up every other email in the queue.
SMTP_TIMEOUT_SECONDS = 10


@dataclass(frozen=True, slots=True)
class OutgoingEmail:
    """One plain-text email to one person. The sender adds the From address."""

    to: str
    subject: str
    text: str


class EmailSender(Protocol):
    """Anything that can send an email.

    A Protocol is an interface matched by shape: a class with this `send` method is an
    EmailSender without inheriting from it or even importing it. Pyright checks the
    match wherever one is passed. (In C#, a class must name the interface; here it
    doesn't.)
    """

    async def send(self, email: OutgoingEmail) -> None:
        """Hand the email to the mail server.

        Returning means the server accepted it, not that it reached the inbox.
        Raises ExternalServiceError if the server can't be reached or refuses it.
        """
        ...


class SmtpEmailSender:
    """Sends through an SMTP server, opening one connection per email.

    It tries once. Retrying is the outbox's job, so a failure is not retried in two
    places at the same time.
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def send(self, email: OutgoingEmail) -> None:
        message = self._build_message(email)
        settings = self._settings
        password = settings.smtp_password
        try:
            await aiosmtplib.send(
                message,
                hostname=settings.smtp_host,
                port=settings.smtp_port,
                username=settings.smtp_username,
                password=password.get_secret_value() if password else None,
                # Two ways to encrypt SMTP. "tls": encrypted from the first byte
                # (usually port 465). "starttls": connect in the clear, then switch to
                # TLS before the login and the email are sent (usually port 587).
                use_tls=settings.smtp_security == "tls",
                # Always True or False, never the library's default None, which means
                # "encrypt if the server offers it" and falls back to clear text silently.
                start_tls=settings.smtp_security == "starttls",
                timeout=SMTP_TIMEOUT_SECONDS,
            )
        except (aiosmtplib.SMTPException, OSError) as exc:
            # `from exc` keeps the real cause for the log. The message itself stays
            # general, because the server's reply can contain the patient's address.
            raise ExternalServiceError("The email could not be sent.") from exc

    def _build_message(self, email: OutgoingEmail) -> EmailMessage:
        settings = self._settings
        sender = Address(settings.email_from_name, addr_spec=settings.email_from_address)

        message = EmailMessage()
        message["From"] = sender
        # Address() accepts exactly one address. A plain string "a@x.com, b@y.com" would
        # quietly send to both. It also raises ValueError on a line break, which could
        # otherwise add extra headers such as Bcc (header injection).
        message["To"] = Address(addr_spec=email.to)
        message["Subject"] = email.subject
        message["Date"] = localtime()
        # Without `domain`, Python puts this computer's own name in the Message-ID.
        message["Message-ID"] = make_msgid(domain=sender.domain)
        message.set_content(email.text)
        return message
