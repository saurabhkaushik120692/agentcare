"""add password email kinds

Revision ID: 4b2cbc7636d8
Revises: 9027dde48c8d
Create Date: 2026-12-26 14:21:05.218492+00:00

Written by hand: autogenerate does not compare the values listed in a CHECK.
"""

from collections.abc import Sequence

from alembic import op

# Revision identifiers, used by Alembic to order the migrations.
revision: str = "4b2cbc7636d8"
down_revision: str | Sequence[str] | None = "9027dde48c8d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # A CHECK can't be changed, only replaced. Postgres runs a migration in one
    # transaction, so no other connection ever sees the table without it.
    # op.f() marks a name as final. Without it, the naming convention adds its prefix again.
    op.drop_constraint(op.f("ck_email_outbox_kind"), "email_outbox", type_="check")
    op.create_check_constraint(
        op.f("ck_email_outbox_kind"),
        "email_outbox",
        "kind IN ('activation', 'already_registered', 'password_reset', 'password_changed')",
    )


def downgrade() -> None:
    """Downgrade schema."""
    # The old CHECK refuses the new kinds, so their rows have to go first. They are only
    # a record of emails; no account data is lost.
    op.execute("DELETE FROM email_outbox WHERE kind IN ('password_reset', 'password_changed')")
    op.drop_constraint(op.f("ck_email_outbox_kind"), "email_outbox", type_="check")
    op.create_check_constraint(
        op.f("ck_email_outbox_kind"),
        "email_outbox",
        "kind IN ('activation', 'already_registered')",
    )
