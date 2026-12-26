# ADR 0012: Registration, activation links and the email outbox

- Status: Accepted
- Date: 2026-12-26

## Context
ADR 0004 lets patients register themselves and staff register walk-ins. ADR 0005 gives
walk-ins an emailed activation link, and ADR 0008 sends email through an outbox and a
worker. Building this needed decisions they left open: when a self-registered patient
chooses a password, who creates the link, what the pages reveal, and how concurrent
requests stay correct.

This ADR refines 0004, 0005 and 0008. It changes two details of ADR 0008: the outbox is
polled every 5 seconds instead of 30, and email retries do not use `tenacity`. It also
sets a longer minimum password than the seed script uses.

## Decision
### Accounts and links
1. **One activation flow.** Self sign-up and walk-in both create a user without a
   password. The patient chooses it after opening the emailed link, then signs in on the
   login page. "Not activated" means `password_hash IS NULL`; there is no extra column.
2. **Opening a link changes nothing.** Only submitting the password form uses the link.
3. **Link rules.** A link lasts 72 hours and works once. Resending leaves older links
   valid; using any link ends them all. Correcting the email cancels them all.
4. **Limit.** At most one email per user every 5 minutes. Staff are told when they hit
   the limit, the public page is not. Correcting an email skips the wait, because the
   last email went to a different address.
5. **Passwords**: 15 to 1,024 characters, no composition rules, not the user's own name
   or email.

### What the pages reveal
6. **Public sign-up always answers "Check your email".** What happens depends on the
   account behind the email:

   | The email belongs to | What happens |
   |---|---|
   | Nobody | Create the account, send a link |
   | A self sign-up, not activated | Update the details, send a new link |
   | A walk-in, not activated | Keep the details staff entered, send a new link |
   | An activated account, any role | Send "You already have an account" |
   | A deactivated account | Send nothing, write a log line |

7. **Staff are told** when an email is in use, with a link to that patient. They type a
   walk-in's email twice.
8. **The activation page** sends `Referrer-Policy: no-referrer` and never shows whose
   account it is. Links are built from `AGENTCARE_PUBLIC_BASE_URL`, never from the
   request's `Host` header.
9. **CSRF.** `/register` uses the double-submit cookie of ADR 0011, now shared code in
   `app/web/forms.py`. `/activate` has no CSRF token: it uses no cookie, and the secret in
   the link is the permission.

### Sending email
10. **The outbox row says whom to email and which kind**, not the text. The worker
    creates the token and writes the email just before sending.
11. **One email takes several commits**: claim the row, save the token, send, then mark it
    sent. A claimed row is left alone for 5 minutes.
12. **The outbox does the retries**: up to 5 attempts, after waits of 1 minute, 5 minutes,
    30 minutes and 2 hours. Then the row is `failed`, logged as an error and shown on the
    patient's page.
13. **No text typed by a visitor goes into an email**, not even the patient's name.

### Data and concurrency
14. **The `users` row is the one lock per account.** Whoever changes the password, the
    email or the links locks it first, then checks again what they read before.
15. **`patient_profiles`** holds only `user_id`, `date_of_birth` and
    `registered_by_user_id`. More fields wait for a screen that needs them.
16. **Phone numbers** are stored in E.164 form (`+919876543210`), using `phonenumbers`.
    `AGENTCARE_DEFAULT_PHONE_REGION` (default `IN`) applies when no country is typed.
17. **`Perm.REGISTER_PATIENTS`** goes to staff, doctor and admin. Routes and services both
    check it.
18. **`audit_events` starts here**: registering, resending, correcting an email and
    activating. Rows hold ids and field names, never values. "Append-only" is a rule in
    our code; the database does not enforce it.

## Why
- **Password after the link**: if it were chosen on the form, someone could sign up with
  your email and their password, and wait for the front desk to add your records to that
  account (account pre-hijacking). This way only the mailbox owner can set a password.
- **Opening changes nothing**: many mail systems open every link to scan it.
- **The worker creates the token**: only its hash is ever stored. A finished email in the
  outbox would put a working link in the database.
- **5 seconds**: someone is waiting for the email. An empty look is one indexed query.
- **Outbox retries only**: `tenacity` inside the sender would multiply the attempts, and
  its waits would be lost on a restart.
- **Several commits**: no lock or database connection is held while the mail server is
  slow. If the worker dies after sending, the patient gets a second working link. The
  opposite order could lose the email.
- **No names in emails**: otherwise a stranger could receive "You won! Go to
  evil.example" from our own address.
- **One lock, taken first**: resending, correcting and activating at the same moment cannot
  deadlock, and a cancelled link cannot slip through.
- **15 characters**: NIST SP 800-63B-4 requires it when a password is the only factor,
  and forbids composition rules.

## Alternatives considered
- **Password on the sign-up form, signed in at once**: quicker, but open to
  pre-hijacking, even if the email is confirmed afterwards.
- **Signing in automatically after activation**: one step less, but whoever holds the link
  is signed in at once. Login stays the only place that creates sessions.
- **Sending in the request**: slow pages, and a mail outage would break sign-up.
- **Storing the finished email**, blanked after sending or encrypted: readable while it
  waits, or one more key to manage.
- **Cancelling older links on resend**: anyone who knows an email could keep cancelling
  its owner's link through the public form.
- **Saying "this email is already registered"**: tells a stranger who is a patient here.
- **A 12-character minimum**: easier for patients, but below the NIST guidance.
- **Our own regular expression for phone numbers**: breaks on real numbers.

## Consequences
- No new links go out while email delivery is down, and the worker must run next to the
  web app. Staff can still register and look up patients.
- Every patient needs their own email address. A child sharing a parent's cannot be
  registered yet.
- **A mistyped walk-in email sends the link to a stranger**, who could activate the
  account. Once that has happened, staff cannot correct the email. Before real patients
  use this, the activation page should also ask for the date of birth and count attempts.
- The sign-up answer is the same for every email, but its response time is not equalized.
- There is no password reset yet. It can reuse the links, the outbox and the worker.
- New passwords are not checked against a list of common ones, which NIST also requires.
- Failed emails are visible per patient and in the log. The admin list that ADR 0008
  mentions does not exist yet.
- nginx must not log query strings: they contain activation tokens and staff searches.
- Used and expired tokens and sent outbox rows stay until the planned cleanup job.
