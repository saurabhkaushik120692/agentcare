# ADR 0013: Password reset

- Status: Accepted
- Date: 2026-12-26

## Context
Without a reset, someone who forgets their password loses their account. ADR 0012 built
emailed links, the outbox and the worker, and ADR 0005 already reserved a
`password_reset` token purpose. This ADR records how they are reused, and two weaknesses
in earlier code that a reset would have exposed.

It refines ADR 0012 and changes one of its rules: the limit of one email per 5 minutes is
now counted per kind of email.

## Decision
1. **Flow.** `/forgot-password` asks for an email, the link opens `/reset-password`, and
   the user then signs in on the login page. It works for every role.
2. **The page always answers "Check your email".** What we send depends on the account:

   | The email belongs to | What we send |
   |---|---|
   | An activated account | A reset link |
   | An account without a password | An activation link |
   | Nobody, or a deactivated account | Nothing |

3. **The link lasts 1 hour and works once.** Opening it changes nothing, and using one ends
   the others. The token's purpose is checked, so activation and reset links do not work
   on each other's page.
4. **A reset signs the user out everywhere**, by deleting all their sessions.
5. **A "Your password was changed" email** follows every reset, without the 5-minute limit.
6. **Password rules** are those of ADR 0012.
7. **The email limit is counted per kind.**
8. **Login locks the user's row after a correct password and looks again.** If the stored
   hash changed meanwhile, the password is checked against the new one.
9. **Audit**: a completed reset is recorded. A request is only logged.
10. **The rules shared by activation and reset** are plain functions in
    `app/services/accounts.py`.
11. **A test compares every enum column's CHECK in the database with its Python enum**,
    because Alembic's autogenerate does not notice when a value is added.

## Why
- **1 hour**: the link opens an account that is in use, and the person is waiting for it.
- **Signing out everywhere**: whoever stole the old password may still be signed in.
- **The email afterwards**: the owner finds out if it was not them. It tells them to secure
  their mailbox first, because whoever reset the password could read it.
- **A limit per kind**: with one shared limit, a stranger could keep submitting someone's
  address on the sign-up form, and their reset email would never be sent.
- **The second look at login**: checking a password is slow on purpose. A reset could
  finish during that check, and the old password would then start a new session.
- **Checking again rather than refusing**: a login also changes the hash when it upgrades
  it to newer Argon2 settings. A second, correct login must not fail because of that.
- **No audit event for a request**: anyone can ask for any email, so strangers could fill
  the table.

## Alternatives considered
- **A 15-minute link**: safer, but it fails when email is slow. 72 hours, as for
  activation, is too long for an account in use.
- **Asking whether to sign out other devices**: one more question at a stressful moment.
- **Signing in automatically after the reset**: OWASP advises against it, and login stays
  the only place that creates sessions.
- **Security questions**: answers are easy to guess or look up.
- **Admins reset staff passwords**: needs user management screens we do not have, and the
  admin would know the password.
- **A base class for the two services**: ties them together and hides where a method
  comes from.

## Consequences
- Whoever controls a mailbox controls the account, admin accounts included. A second
  factor for staff and admins would fix that, and is not planned for phase 1.
- Losing access to the mailbox means losing the account, until staff can change the email
  of an activated account.
- There is no "change password" page yet. A signed-in user can use `/forgot-password`.
- As with sign-up, the answer is the same for every email, but its response time is not
  equalized.
- Each successful login now takes a row lock for a moment. Two logins of the same user
  wait for each other; different users do not.
