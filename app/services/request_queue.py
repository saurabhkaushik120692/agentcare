"""Working through everyone's care requests, for staff."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import RequestContext
from app.core.errors import AlreadyChanged, DepartmentUnavailable, InvalidMove, NotFound
from app.core.permissions import Perm
from app.models import Escalation, Move, RunStatus, Step, WorkflowRun
from app.repositories import DepartmentRepository, EscalationRepository, WorkflowRunRepository
from app.schemas.department import DepartmentView
from app.schemas.request_queue import (
    QueueItem,
    QueueList,
    RequestDetail,
    RequestQueue,
    TriageForm,
)
from app.services import workflow
from app.services.patients import summarize as summarize_patient
from app.workflow.rules import RunState
from app.workflow.wording import staff_status

# The most requests shown in one list. The oldest come first, so the rest move up as staff
# work through them.
QUEUE_LIMIT = 100


def queue_item(run: WorkflowRun, escalation: Escalation | None = None) -> QueueItem:
    care_request = run.care_request
    department = care_request.department
    return QueueItem(
        id=care_request.id,
        patient_name=care_request.patient.user.full_name,
        description=care_request.description,
        created_at=care_request.created_at,
        intent=care_request.intent,
        department_name=department.name if department else None,
        escalation_reason=escalation.reason if escalation else None,
    )


class RequestQueueService:
    def __init__(self, db: AsyncSession, ctx: RequestContext) -> None:
        self.db = db
        self.ctx = ctx
        self.runs = WorkflowRunRepository(db)
        self.escalations = EscalationRepository(db)
        self.departments = DepartmentRepository(db)

    async def queue(self, step: Step) -> RequestQueue:
        """The requests waiting at `step`, and the paused ones of every step."""
        self.ctx.require(Perm.MANAGE_CARE_REQUESTS)
        waiting = await self.runs.list_active(step, limit=QUEUE_LIMIT)
        escalations = await self.escalations.list_open(limit=QUEUE_LIMIT)
        counts = await self.runs.count_active_by_step()
        return RequestQueue(
            escalated=QueueList(
                items=[queue_item(escalation.run, escalation) for escalation in escalations],
                total=await self.escalations.count_open(),
            ),
            waiting=QueueList(
                items=[queue_item(run) for run in waiting], total=counts.get(step, 0)
            ),
            counts=counts,
        )

    async def get(self, request_id: int) -> RequestDetail:
        """Raises NotFound."""
        self.ctx.require(Perm.MANAGE_CARE_REQUESTS)
        run = await self._load(request_id)
        care_request = run.care_request
        department = care_request.department
        escalation = await self.escalations.get_open(run.id)
        state = RunState(run.current_step, run.status)
        return RequestDetail(
            id=care_request.id,
            version=run.version,
            patient=summarize_patient(care_request.patient),
            description=care_request.description,
            created_at=care_request.created_at,
            status_text=staff_status(state),
            intent=care_request.intent,
            department=DepartmentView.model_validate(department) if department else None,
            can_triage=state == RunState(Step.TRIAGE, RunStatus.ACTIVE),
            escalation_reason=escalation.reason if escalation else None,
            escalation_note=escalation.note if escalation else None,
        )

    async def department_choices(self) -> list[DepartmentView]:
        """The departments that a request can be sent to."""
        self.ctx.require(Perm.MANAGE_CARE_REQUESTS)
        return [
            DepartmentView.model_validate(row)
            for row in await self.departments.list_all()
            if row.is_active
        ]

    async def triage(self, request_id: int, form: TriageForm, *, seen_version: int) -> None:
        """Save what the patient needs and who handles it, and move on to the next step.

        `seen_version` is RequestDetail.version from the page that was open. Raises
        NotFound, AlreadyChanged, InvalidMove or DepartmentUnavailable.
        """
        self.ctx.require(Perm.MANAGE_CARE_REQUESTS)
        run = await self._load(request_id)
        # transition() checks the version too, but here it must come before the step: if a
        # colleague has just triaged this request, "already changed" is the real reason.
        if run.version != seen_version:
            raise AlreadyChanged()
        # "Complete the step" is allowed at every step. Without this check, a hand-made form
        # could use triage to complete the scheduling of a request that has no appointment.
        if (run.current_step, run.status) != (Step.TRIAGE, RunStatus.ACTIVE):
            raise InvalidMove()

        department = None
        if form.department_id is not None:
            department = await self.departments.get(form.department_id)
            # It may have been deactivated since the page was opened.
            if department is None or not department.is_active:
                raise DepartmentUnavailable()

        # Before transition(), which reads the intent to find the next step.
        run.care_request.intent = form.intent
        run.care_request.department = department
        await workflow.transition(
            self.db,
            self.ctx,
            run,
            Move.COMPLETE_STEP,
            seen_version=seen_version,
            output=form.model_dump(mode="json"),
        )
        await self.db.commit()

    async def _load(self, request_id: int) -> WorkflowRun:
        run = await self.runs.get_latest(request_id)
        if run is None:
            raise NotFound("We could not find this request.")
        return run
