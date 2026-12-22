"""Research task use cases.

The transaction boundary for everything the API does. The API process never
executes a research task: it writes rows and enqueues work, so a long model
call can never block a request handler (ADR-001).
"""

from __future__ import annotations

import base64
import binascii
import uuid
from collections.abc import Awaitable
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, tuple_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.queue.base import TaskQueue
from app.core.config import Settings
from app.core.logging import get_logger
from app.db.models import (
    ApprovalEvent,
    ClaimSource,
    Report,
    ReportClaim,
    ResearchTask,
    Source,
    WorkflowStep,
)
from app.domain.enums import ApprovalAction, ReportStatus, TaskStatus
from app.domain.errors import (
    ApprovalRequiredError,
    ConflictError,
    NotFoundError,
    QueueUnavailableError,
    ValidationError,
)
from app.services.admission import AdmissionService

log = get_logger(__name__)

MAX_PAGE_SIZE = 50

#: PostgreSQL ``unique_violation``.
_UNIQUE_VIOLATION = "23505"

#: The constraint behind idempotency. Only a violation of *this* uniqueness may
#: be recovered from: a ``uq_research_tasks_graph_thread_id`` collision is a
#: real fault and must surface rather than be reported as an idempotent hit.
_IDEMPOTENCY_CONSTRAINT = "uq_research_tasks_idempotency"


def _is_idempotency_conflict(exc: IntegrityError) -> bool:
    """True only for a unique violation of ``uq_research_tasks_idempotency``.

    The constraint name is what makes this specific, and reaching it takes one
    hop: SQLAlchemy's asyncpg dialect raises its own ``IntegrityError`` as
    ``exc.orig``, which carries the SQLSTATE but no constraint name. The driver
    exception underneath -- ``exc.orig.__cause__`` -- is the one with
    ``constraint_name``. Both are checked so a dialect that surfaces the name
    directly also works.

    Anything whose constraint cannot be identified returns False and is
    re-raised. Guessing from the message text would eventually mistake some
    other conflict for an idempotent retry.
    """
    for candidate in (getattr(exc.orig, "__cause__", None), exc.orig):
        name = getattr(candidate, "constraint_name", None)
        if name is not None:
            return bool(
                name == _IDEMPOTENCY_CONSTRAINT
                and getattr(candidate, "sqlstate", _UNIQUE_VIOLATION) == _UNIQUE_VIOLATION
            )
    return False


def _encode_cursor(moment: datetime, task_id: uuid.UUID) -> str:
    """Opaque keyset cursor. Keyset, not offset, so pagination is stable
    while new tasks arrive."""
    return base64.urlsafe_b64encode(f"{moment.isoformat()}|{task_id}".encode()).decode()


def _decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        raw = base64.urlsafe_b64decode(cursor.encode()).decode()
        moment, _, task_id = raw.partition("|")
        return datetime.fromisoformat(moment), uuid.UUID(task_id)
    except (ValueError, binascii.Error) as exc:
        raise ValidationError("The pagination cursor is not valid.", cursor=cursor) from exc


class TaskService:
    """Use cases for creating, reading and approving research tasks."""

    def __init__(self, session: AsyncSession, settings: Settings, queue: TaskQueue) -> None:
        self._session = session
        self._settings = settings
        self._queue = queue

    # -- commands --------------------------------------------------------

    @staticmethod
    async def _enqueue(awaitable: Awaitable[None]) -> None:
        """Run a queue operation, turning a broker outage into a domain error.

        Everything in the surrounding unit of work rolls back, so a failed
        enqueue leaves no task row that nothing will ever pick up.
        """
        try:
            await awaitable
        except Exception as exc:
            log.error("queue_unavailable", error=type(exc).__name__)
            raise QueueUnavailableError() from exc

    async def create(
        self,
        *,
        session_id: str,
        question: str,
        constraints: dict[str, object] | None = None,
        idempotency_key: str | None = None,
        access_code: str | None = None,
    ) -> ResearchTask:
        """Create a task and queue it.

        Budgets and provenance are captured from the resolved configuration
        now, so a later configuration change cannot retroactively alter what a
        running task was permitted to spend, nor what a finished report claims
        produced it.

        Admission runs **before** anything is written: daily ceilings, the
        per-session limit, and whether this request may reach a live provider
        at all. The providers it returns are recorded on the row, and the
        worker honours that record rather than re-reading configuration --
        so a task admitted to the offline profile stays there even if the
        deployment is configured for live providers.
        """
        if idempotency_key:
            existing = await self._task_for_idempotency_key(session_id, idempotency_key)
            if existing is not None:
                log.info(
                    "task_create_idempotent_hit",
                    task_id=str(existing.id),
                    idempotency_key=idempotency_key,
                )
                return existing

        admission = AdmissionService(self._session, self._settings)
        decision = await admission.admit(session_id=session_id, access_code=access_code)

        task = ResearchTask(
            session_id=session_id,
            idempotency_key=idempotency_key,
            question=question.strip(),
            constraints_json=dict(constraints or {}),
            status=TaskStatus.QUEUED,
            search_mode=decision.search_mode,
            llm_provider=decision.llm_provider,
            max_tokens_budget=self._settings.llm_max_tokens_per_task,
            max_calls_budget=self._settings.llm_max_calls_per_task,
        )

        # The lookup above cannot close the race on its own: concurrent retries
        # of the same key all pass it before any of them commits, so they all
        # arrive here and the database rejects the duplicates. That rejection is
        # the authority -- recover from it rather than trying to out-read it.
        #
        # The insert runs inside a SAVEPOINT so the failure can be rolled back
        # without losing the request's transaction, which still holds the
        # advisory lock admission took and the recovery lookup below needs. The
        # `add` belongs inside the savepoint too: a flush that fails on an
        # instance added outside it leaves the Session in PendingRollbackError,
        # and then no statement can run on it -- recovery lookup included.
        try:
            async with self._session.begin_nested():
                self._session.add(task)
                await self._session.flush()
        except IntegrityError as exc:
            if not (idempotency_key and _is_idempotency_conflict(exc)):
                raise
            winner = await self._task_for_idempotency_key(session_id, idempotency_key)
            if winner is None:
                # The constraint fired but the row is not there: not the race
                # this handles, and not something to report as a success.
                raise
            log.info(
                "task_create_idempotent_race",
                task_id=str(winner.id),
                idempotency_key=idempotency_key,
            )
            # Deliberately no record_task_started and no enqueue: this request
            # started nothing. The request that won did both.
            return winner

        # The checkpoint thread is the task itself, so a resume can always
        # find the right graph state without a second lookup table.
        task.graph_thread_id = str(task.id)
        await self._session.flush()

        await admission.record_task_started()
        await self._enqueue(self._queue.enqueue_run(str(task.id)))
        log.info(
            "task_created",
            task_id=str(task.id),
            status=task.status.value,
            live=decision.live,
            llm_provider=decision.llm_provider.value,
            search_mode=decision.search_mode.value,
        )
        return task

    async def _task_for_idempotency_key(
        self, session_id: str, idempotency_key: str
    ) -> ResearchTask | None:
        """The task this session already created under this key, if any."""
        # Annotated rather than returned straight through: Session.scalar is
        # typed as returning Any, and mypy rejects passing that off as the
        # declared return type.
        found: ResearchTask | None = await self._session.scalar(
            select(ResearchTask).where(
                ResearchTask.session_id == session_id,
                ResearchTask.idempotency_key == idempotency_key,
            )
        )
        return found

    async def approve(
        self, *, task_id: uuid.UUID, session_id: str, feedback: str | None = None
    ) -> tuple[ResearchTask, int]:
        """Record approval and queue the graph's continuation.

        Only a task actually waiting at the approval gate may be approved;
        approving anything else would fabricate a decision about a report that
        does not exist yet.
        """
        task = await self.get(task_id=task_id, session_id=session_id)
        if task.status is not TaskStatus.AWAITING_APPROVAL:
            raise ConflictError(
                f"This task is {task.status.value}, so it cannot be approved. "
                "Only a task awaiting approval can be approved.",
                status=task.status.value,
            )

        version = await self._latest_report_version(task_id)
        self._session.add(
            ApprovalEvent(
                task_id=task_id,
                report_version=version,
                session_id=session_id,
                action=ApprovalAction.APPROVE,
                feedback=feedback,
            )
        )
        task.status = TaskStatus.APPROVED

        report = await self._session.scalar(
            select(Report).where(Report.task_id == task_id, Report.version == version).limit(1)
        )
        if report is not None:
            report.status = ReportStatus.APPROVED

        await self._session.flush()
        await self._queue.enqueue_resume(
            str(task_id), {"action": ApprovalAction.APPROVE.value, "feedback": feedback}
        )
        log.info("task_approved", task_id=str(task_id), report_version=version)
        return task, version

    # -- queries ---------------------------------------------------------

    async def get(self, *, task_id: uuid.UUID, session_id: str) -> ResearchTask:
        """Fetch a task owned by this session.

        A task belonging to another session is reported as missing rather than
        forbidden, so the endpoint does not confirm that an id exists.
        """
        task = await self._session.scalar(
            select(ResearchTask).where(
                ResearchTask.id == task_id,
                ResearchTask.session_id == session_id,
                ResearchTask.deleted_at.is_(None),
            )
        )
        if task is None:
            raise NotFoundError("No such research task.", task_id=str(task_id))
        return task

    async def list_for_session(
        self, *, session_id: str, limit: int = 20, cursor: str | None = None
    ) -> tuple[list[ResearchTask], str | None]:
        """Newest first, keyset-paginated."""
        size = max(1, min(limit, MAX_PAGE_SIZE))
        query = (
            select(ResearchTask)
            .where(
                ResearchTask.session_id == session_id,
                ResearchTask.deleted_at.is_(None),
            )
            .order_by(ResearchTask.created_at.desc(), ResearchTask.id.desc())
            .limit(size + 1)
        )
        if cursor:
            moment, last_id = _decode_cursor(cursor)
            # Row-value comparison, so the keyset matches the composite
            # index (created_at DESC, id) rather than filtering in Python.
            query = query.where(
                tuple_(ResearchTask.created_at, ResearchTask.id) < (moment, last_id)
            )

        rows = list((await self._session.scalars(query)).all())
        next_cursor: str | None = None
        if len(rows) > size:
            rows = rows[:size]
            tail = rows[-1]
            next_cursor = _encode_cursor(tail.created_at, tail.id)
        return rows, next_cursor

    async def steps(self, *, task_id: uuid.UUID, session_id: str) -> list[WorkflowStep]:
        """The workflow timeline, oldest first, including failed attempts."""
        await self.get(task_id=task_id, session_id=session_id)
        rows = await self._session.scalars(
            select(WorkflowStep)
            .where(WorkflowStep.task_id == task_id)
            .order_by(WorkflowStep.started_at, WorkflowStep.attempt)
        )
        return list(rows.all())

    async def _latest_report_version(self, task_id: uuid.UUID) -> int:
        version = await self._session.scalar(
            select(Report.version)
            .where(Report.task_id == task_id)
            .order_by(Report.version.desc())
            .limit(1)
        )
        return int(version or 1)

    async def request_revision(
        self, *, task_id: uuid.UUID, session_id: str, feedback: str
    ) -> tuple[ResearchTask, int]:
        """Send a report back for revision and resume the graph.

        Revisions are capped: each one re-plans and re-retrieves, so an
        unbounded loop would be an unbounded spend. The cap is reported as a
        conflict rather than silently ignored.
        """
        task = await self.get(task_id=task_id, session_id=session_id)
        if task.status is not TaskStatus.AWAITING_APPROVAL:
            raise ConflictError(
                f"This task is {task.status.value}, so a revision cannot be requested. "
                "Only a task awaiting approval can be revised.",
                status=task.status.value,
            )

        rounds = await self._revision_count(task_id)
        limit = self._settings.max_revision_rounds
        if rounds >= limit:
            raise ConflictError(
                f"This task has already been revised {rounds} time(s), which is the "
                f"configured limit of {limit}. Approve the current version or start a "
                "new task.",
                revisions_used=rounds,
                limit=limit,
            )

        version = await self._latest_report_version(task_id)
        self._session.add(
            ApprovalEvent(
                task_id=task_id,
                report_version=version,
                session_id=session_id,
                action=ApprovalAction.REQUEST_REVISION,
                feedback=feedback,
            )
        )
        task.status = TaskStatus.RUNNING
        await self._session.flush()

        await self._queue.enqueue_resume(
            str(task_id),
            {"action": ApprovalAction.REQUEST_REVISION.value, "feedback": feedback},
        )
        log.info(
            "revision_requested",
            task_id=str(task_id),
            report_version=version,
            round=rounds + 1,
        )
        return task, version

    async def sources(self, *, task_id: uuid.UUID, session_id: str) -> list[Source]:
        """Retrieved sources in the order used to label them for the model."""
        await self.get(task_id=task_id, session_id=session_id)
        rows = await self._session.scalars(
            select(Source)
            .where(Source.task_id == task_id)
            .order_by(Source.subtask_index, Source.rank, Source.id)
        )
        return list(rows.all())

    async def report(
        self, *, task_id: uuid.UUID, session_id: str, version: int | None = None
    ) -> Report:
        """The requested report version, or the latest if none is given."""
        await self.get(task_id=task_id, session_id=session_id)
        query = select(Report).where(Report.task_id == task_id)
        query = (
            query.where(Report.version == version)
            if version is not None
            else query.order_by(Report.version.desc()).limit(1)
        )
        report = await self._session.scalar(query)
        if report is None:
            raise NotFoundError(
                "No report exists for this task yet.",
                task_id=str(task_id),
                version=version,
            )
        return report

    async def claims(
        self, *, task_id: uuid.UUID, session_id: str, version: int | None = None
    ) -> list[tuple[ReportClaim, list[uuid.UUID]]]:
        """Claims for a report version, each with the sources supporting it."""
        report = await self.report(task_id=task_id, session_id=session_id, version=version)
        claims = list(
            (
                await self._session.scalars(
                    select(ReportClaim)
                    .where(ReportClaim.report_id == report.id)
                    .order_by(ReportClaim.ordinal)
                )
            ).all()
        )
        links = (
            await self._session.execute(
                select(ClaimSource.claim_id, ClaimSource.source_id).where(
                    ClaimSource.claim_id.in_([c.id for c in claims] or [uuid.uuid4()])
                )
            )
        ).all()

        by_claim: dict[uuid.UUID, list[uuid.UUID]] = {}
        for claim_id, source_id in links:
            by_claim.setdefault(claim_id, []).append(source_id)
        return [(claim, by_claim.get(claim.id, [])) for claim in claims]

    async def export_markdown(self, *, task_id: uuid.UUID, session_id: str) -> tuple[str, int]:
        """Return the approved report's Markdown, or refuse.

        The approval gate is the product: an unapproved report is not
        exportable, and this is the single place that rule is enforced.
        """
        task = await self.get(task_id=task_id, session_id=session_id)
        if task.status is not TaskStatus.APPROVED:
            raise ApprovalRequiredError(
                f"This task is {task.status.value}. A report can only be exported after "
                "a human has approved it.",
                status=task.status.value,
            )
        report = await self.report(task_id=task_id, session_id=session_id)
        return report.content_markdown, report.version

    async def _revision_count(self, task_id: uuid.UUID) -> int:
        count = await self._session.scalar(
            select(func.count())
            .select_from(ApprovalEvent)
            .where(
                ApprovalEvent.task_id == task_id,
                ApprovalEvent.action == ApprovalAction.REQUEST_REVISION,
            )
        )
        return int(count or 0)


async def purge_tasks_older_than(session: AsyncSession, *, retention_days: int) -> int:
    """Hard-delete tasks past the retention window.

    Cascades remove steps, sources, reports, claims, evidence links,
    approvals and ledger rows: leftover visitor research content is a privacy
    problem, not just untidy data.

    A plain function rather than a ``TaskService`` method because it needs
    only a session. Requiring the service -- and therefore a queue -- to run a
    sweep that enqueues nothing would make the worker construct a collaborator
    it has no use for.
    """
    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    rows = await session.scalars(select(ResearchTask).where(ResearchTask.created_at < cutoff))
    count = 0
    for task in rows.all():
        await session.delete(task)
        count += 1
    log.info("tasks_purged", count=count, retention_days=retention_days, cutoff=cutoff.isoformat())
    return count
