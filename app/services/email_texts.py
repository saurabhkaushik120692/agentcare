"""The wording of every email the app sends.

Plain functions instead of template files: the texts are short, and Pyright checks that
each one gets the values it needs.

Never put a name, or anything else a visitor typed, into these texts. Anyone can type any
email address into the sign-up form, so a "name" such as "You won! Go to evil.example"
would be delivered to a stranger in an email that really comes from us.
"""

from app.integrations.email import OutgoingEmail


def activation_email(to: str, link: str, valid_hours: int) -> OutgoingEmail:
    return OutgoingEmail(
        to=to,
        subject="Activate your AgentCare account",
        text=f"""Hello,

An AgentCare patient account was created with this email address.
To start using it, open this link and choose a password:

{link}

The link works once and expires in {valid_hours} hours.

If you did not expect this email, you can ignore it. Nobody can sign in to the
account without this link.

AgentCare
""",
    )


def already_registered_email(to: str, login_link: str) -> OutgoingEmail:
    return OutgoingEmail(
        to=to,
        subject="You already have an AgentCare account",
        text=f"""Hello,

Someone tried to sign up to AgentCare with this email address, but it already
has an account. If that was you, sign in here:

{login_link}

If it was not you, you can ignore this email. Your account has not changed.

AgentCare
""",
    )
