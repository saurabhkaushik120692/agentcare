# ADR 0014: Departments, care requests and triage

- Status: Accepted
- Date: 2026-12-27

## Context
ADR 0005 planned the tables and ADR 0006 the state machine. This ADR records how they were
built: departments and doctors, submitting a request, the emergency check, the staff queue
and triage. Booking comes later, so after triage a request waits under "Ready for
scheduling".

It refines ADRs 0005, 0006 and 0007.

## Decision

**Departments and doctors**
1. A doctor belongs to one department, and their name is unique in it.
2. Departments and doctors are deactivated, never deleted. Inactive ones are not offered
   for new choices, and existing requests keep them.

**The state machine**

3. The rules are a pure function, `next_state()` in `app/workflow/rules.py`. Saving is done
   by `transition()` and `escalate()` in `app/services/workflow.py`.
4. **"Return to triage" is a new move**, from scheduling or documents. The earlier choices
   are kept as a starting point.
5. **Two people, one request**: every staff form sends back the run's version, and the
   version counter catches two clicks at the same instant. The slower person sees how the
   request looks now, and nothing of theirs is saved.
6. The history (`workflow_steps`) has one row per move, with ids and choices only.

**Submitting**

7. A patient can cancel a request but not edit it.
8. Submitting locks the patient's user row. The same text as in an open request leads to
   that request, and a patient has at most 5 open requests. The limit does not apply to
   possible emergencies, nor to staff.
9. Staff can submit for a patient. The request then belongs to the patient like any other,
   and shows who wrote it down.

**Emergencies**

10. A fixed list of English phrases is checked on every submit. A match pauses the request
    and puts it on top of every tab of the staff queue. The patient is told to call the
    number in `AGENTCARE_EMERGENCY_NUMBER`, 112 by default.
11. Any staff member or doctor can end a pause, and must write what they found out.
12. **A patient can cancel a possible emergency** before staff have looked at it.

**Privacy**

13. The patient's words are stored only in `care_requests.description`. They and the notes
    of staff never go into logs, audit events, workflow steps or emails, and pages that
    show them are not cached.
14. Staff cancel with a reason, stored in `workflow_runs.cancel_reason`. The patient reads
    it.
15. Patients use `/my/requests` and staff use `/requests`, each with its own service.

## Why
- **`transition()` is in `services/`**, not in `workflow/` as ADRs 0006 and 0007 say: it
  uses a repository and writes audit events. `workflow/` now holds only code that needs no
  database, which can be tested for every combination in milliseconds.
- **Return to triage**: without it, a wrong department could only be fixed by cancelling.
  In phase 2 it is also how a person corrects an agent.
- **The check warns too often on purpose**: "no chest pain" matches too. A missed emergency
  is far worse than a false alarm.
- **Cancelling stays possible for a possible emergency**: the patient decides about their
  own request, and a false alarm can be withdrawn at once.
- **Separate services**: patient queries always filter by owner and staff queries never do.
  In one shared service, a forgotten filter would show somebody else's health information.

## Alternatives considered
- **Many departments per doctor**: every screen and query gets harder for a rare case.
- **Refusing to deactivate a department with open requests**: one old request could block
  an admin.
- **Locking the row while staff read a request**: a lock lasts for one database
  transaction, not for minutes of reading. An "assigned to" field would need rules for
  abandoned work.
- **An LLM for the emergency check**: it can be down or wrong. In phase 2 it may add
  alarms, but never remove one.
- **Blocking cancellation until staff have looked**: safer, but a false alarm could not be
  withdrawn, and patients would lose control over their own request.
- **The cancel reason in the history's JSON**: no migration, but it breaks the rule "ids
  and choices only", and the database could not limit its length.
- **A page per status instead of one queue with tabs**: possible emergencies would be on a
  page that nobody has to open.

## Consequences
- Someone in danger can cancel, and their request then leaves the queue unseen. The history
  still shows it. Blocking it later is one check in `CareRequestService.cancel_mine()`.
- The phrase list is English only, and a clinician must review it before real patients use
  the app.
- Nobody is notified of a possible emergency. Staff see it when they open the queue.
- Each list in the queue shows the oldest 100 requests and the total. There are no pages.
- These columns of ADR 0005 wait until something uses them: `doctors.user_id`, the type and
  requested action of an escalation, and the input and attempt number of a workflow step.
