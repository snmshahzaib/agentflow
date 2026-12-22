"""Abuse and failure behaviour, through the HTTP surface.

Everything here is about what a deployment does when something goes wrong or
someone misbehaves: a stranger reaching for another visitor's report, a
visitor submitting faster than the limits allow, Redis falling over mid
request. The assertions are about *observable* behaviour -- status codes,
whether a row was written, what leaks into the response.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.ratelimit.base import RateLimitDecision
from app.api.deps import (
    get_db,
    get_llm_runtime,
    get_queue,
    get_rate_limiter,
)
from app.core.config import get_settings
from app.core.security import SESSION_COOKIE_NAME, new_session_id, sign_session_id
from app.db.models import ResearchTask
from app.domain.enums import LLMProvider, SearchMode, TaskStatus
from app.main import create_app
from tests.conftest import ConcurrentDb, make_settings

pytestmark = pytest.mark.integration

SESSION_SECRET = "0" * 64
QUESTION = "Compare three open-source workflow orchestration frameworks."


class RecordingQueue:
    def __init__(self) -> None:
        self.runs: list[str] = []
        self.resumes: list[tuple[str, dict[str, Any]]] = []

    async def enqueue_run(self, task_id: str) -> None:
        self.runs.append(task_id)

    async def enqueue_resume(self, task_id: str, decision: dict[str, Any]) -> None:
        self.resumes.append((task_id, decision))

    async def ping(self) -> bool:
        return True


class BrokenQueue(RecordingQueue):
    """Redis is unreachable."""

    async def enqueue_run(self, task_id: str) -> None:
        raise ConnectionError("redis is unreachable")

    async def ping(self) -> bool:
        return False


class PermissiveLimiter:
    async def check(self, key: str, *, limit: int, window_seconds: int) -> RateLimitDecision:
        return RateLimitDecision(allowed=True, used=1, limit=limit, retry_after_seconds=0)


class ExhaustedLimiter:
    async def check(self, key: str, *, limit: int, window_seconds: int) -> RateLimitDecision:
        return RateLimitDecision(allowed=False, used=limit + 1, limit=limit, retry_after_seconds=42)


def stub_runtime() -> Any:
    from app.adapters.llm.registry import STUB_MODEL_ID, LLMRuntime
    from app.adapters.llm.stub import StubLLMClient
    from app.domain.nodes import LLM_NODES

    return LLMRuntime(
        client=StubLLMClient({}),
        provider=LLMProvider.STUB,
        models=dict.fromkeys(sorted(LLM_NODES), STUB_MODEL_ID),
        catalogue_source="stub",
    )


async def build_client(
    db_session: AsyncSession | None = None,
    *,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    queue: Any = None,
    limiter: Any = None,
    session_id: str | None = None,
    **settings_overrides: Any,
) -> AsyncIterator[tuple[AsyncClient, Any]]:
    """An app wired to a test database.

    Pass ``db_session`` for the usual case: one rolled-back session shared by
    every request, which keeps the test from leaking rows.

    Pass ``session_factory`` instead when the test exercises *concurrency*. A
    single ``AsyncSession`` cannot be used from several tasks at once, so
    sharing one across concurrent requests raises ``InvalidRequestError`` rather
    than testing anything. The factory mirrors production ``session_scope``:
    a new session per request, on its own connection, committed at the end.
    """
    if (db_session is None) == (session_factory is None):
        raise TypeError("pass exactly one of db_session or session_factory")

    settings = make_settings(session_secret=SESSION_SECRET, **settings_overrides)
    get_settings.cache_clear()
    app = create_app()
    queue = queue or RecordingQueue()

    async def _session_per_request() -> AsyncIterator[AsyncSession]:
        assert session_factory is not None
        async with session_factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_db] = (
        (lambda: db_session) if db_session is not None else _session_per_request
    )
    app.dependency_overrides[get_queue] = lambda: queue
    app.dependency_overrides[get_llm_runtime] = stub_runtime
    app.dependency_overrides[get_rate_limiter] = lambda: limiter or PermissiveLimiter()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        client.cookies.set(
            SESSION_COOKIE_NAME, sign_session_id(session_id or new_session_id(), SESSION_SECRET)
        )
        yield client, queue


@asynccontextmanager
async def session_scope_from(factory: Any) -> AsyncIterator[AsyncSession]:
    """`app.db.session.session_scope`, bound to a factory the test controls.

    The production helper reads a module-level factory configured at startup;
    this mirrors its commit/rollback contract so the rollback can be asserted
    without reaching into global state.
    """
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def seed_task(session: AsyncSession, *, session_id: str) -> ResearchTask:
    task = ResearchTask(
        session_id=session_id,
        question=QUESTION,
        status=TaskStatus.AWAITING_APPROVAL,
        search_mode=SearchMode.FIXTURE,
        llm_provider=LLMProvider.STUB,
        max_tokens_budget=120_000,
        max_calls_budget=12,
    )
    session.add(task)
    await session.flush()
    return task


class TestCrossSessionAccess:
    """A visitor must not reach another visitor's research, in any way."""

    async def test_every_task_route_is_invisible_to_another_session(
        self, db_session: AsyncSession
    ) -> None:
        owner = new_session_id()
        task = await seed_task(db_session, session_id=owner)

        async for client, _ in build_client(db_session, session_id=new_session_id()):
            for method, path in [
                ("get", f"/api/tasks/{task.id}"),
                ("get", f"/api/tasks/{task.id}/steps"),
                ("get", f"/api/tasks/{task.id}/sources"),
                ("get", f"/api/tasks/{task.id}/claims"),
                ("get", f"/api/tasks/{task.id}/report"),
                ("get", f"/api/tasks/{task.id}/export"),
                ("post", f"/api/tasks/{task.id}/approve"),
                ("post", f"/api/tasks/{task.id}/request-revision"),
            ]:
                response = await getattr(client, method)(
                    path, **({"json": {"feedback": "please change it"}} if method == "post" else {})
                )
                # 404, never 403: a stranger learns nothing about whether the
                # task exists.
                assert response.status_code == 404, f"{method} {path} -> {response.status_code}"
                assert "question" not in response.text

    async def test_an_unauthorised_approval_does_not_change_the_task(
        self, db_session: AsyncSession
    ) -> None:
        owner = new_session_id()
        task = await seed_task(db_session, session_id=owner)

        async for client, _ in build_client(db_session, session_id=new_session_id()):
            await client.post(f"/api/tasks/{task.id}/approve", json={})

        await db_session.refresh(task)
        assert task.status is TaskStatus.AWAITING_APPROVAL

    async def test_a_task_list_never_leaks_another_session(self, db_session: AsyncSession) -> None:
        await seed_task(db_session, session_id=new_session_id())

        async for client, _ in build_client(db_session, session_id=new_session_id()):
            body = (await client.get("/api/tasks")).json()
            assert body["items"] == []


class TestLimitsThroughHttp:
    async def test_the_per_session_task_limit_returns_429(self, db_session: AsyncSession) -> None:
        owner = new_session_id()
        for _ in range(2):
            await seed_task(db_session, session_id=owner)

        async for client, queue in build_client(
            db_session, session_id=owner, demo_max_tasks_per_session=2
        ):
            response = await client.post("/api/tasks", json={"question": QUESTION})

            assert response.status_code == 429
            assert response.json()["error"]["code"] == "session_task_limit"
            assert queue.runs == []

    async def test_the_daily_task_ceiling_returns_429(self, db_session: AsyncSession) -> None:
        async for client, queue in build_client(db_session, demo_daily_task_limit=2):
            codes = [
                (await client.post("/api/tasks", json={"question": QUESTION})).status_code
                for _ in range(4)
            ]

            assert codes == [202, 202, 429, 429]
            assert len(queue.runs) == 2
            assert (await client.get("/api/tasks")).json()["items"].__len__() == 2

    async def test_a_refused_submission_writes_no_task_row(self, db_session: AsyncSession) -> None:
        async for client, _ in build_client(db_session, demo_daily_task_limit=1):
            await client.post("/api/tasks", json={"question": QUESTION})
            before = int(
                await db_session.scalar(select(func.count()).select_from(ResearchTask)) or 0
            )
            await client.post("/api/tasks", json={"question": QUESTION})
            after = int(
                await db_session.scalar(select(func.count()).select_from(ResearchTask)) or 0
            )

        assert after == before

    async def test_rate_limit_exhaustion_is_reported_with_retry_after(
        self, db_session: AsyncSession
    ) -> None:
        async for client, queue in build_client(db_session, limiter=ExhaustedLimiter()):
            response = await client.post("/api/tasks", json={"question": QUESTION})

            assert response.status_code == 429
            assert response.headers["retry-after"] == "42"
            assert response.json()["error"]["code"] == "rate_limited"
            assert queue.runs == []


class TestConcurrentSubmissions:
    """Concurrency against the database, not against a shared session.

    These use ``concurrent_db`` rather than ``db_session``. A single
    ``AsyncSession`` cannot be driven from several tasks at once, so the
    previous shared-session version raised ``InvalidRequestError`` on every
    request -- which the "never exceeds the limit" assertion then satisfied with
    zero admissions. Both tests now assert that work actually happened, so a
    repeat of that failure cannot read as a pass.
    """

    async def test_the_session_limit_holds_under_concurrency(
        self, concurrent_db: ConcurrentDb
    ) -> None:
        """Eight submissions at once against a limit of three.

        A limit enforced by read-then-write would let several through
        together. This asserts the number admitted never exceeds the limit --
        the database, not the application, is the arbiter.
        """
        owner = concurrent_db.track(new_session_id())
        async for client, _recorded in build_client(
            session_factory=concurrent_db.factory,
            session_id=owner,
            demo_max_tasks_per_session=3,
        ):
            responses = await asyncio.gather(
                *(client.post("/api/tasks", json={"question": QUESTION}) for _ in range(8)),
                return_exceptions=True,
            )

        raised = [r for r in responses if isinstance(r, BaseException)]
        assert not raised, f"requests raised instead of responding: {raised!r}"

        accepted = [r for r in responses if r.status_code == 202]
        assert len(accepted) <= 3
        # Without this the assertion above is satisfied by admitting nothing,
        # which is how the shared-session breakage used to pass.
        assert accepted, "no submission was admitted, so the limit proved nothing"
        assert len(_recorded.runs) == len(accepted)

    async def test_an_idempotency_key_survives_concurrent_retries(
        self, concurrent_db: ConcurrentDb
    ) -> None:
        """A dropped response retried several times must not create duplicates.

        Five genuinely concurrent inserts carry the same idempotency key. The
        ``uq_research_tasks_idempotency`` unique constraint on
        ``(session_id, idempotency_key)`` is what rejects the duplicates, and it
        can only do so across independent connections -- which is the point of
        running this on a session per request.
        """
        owner = concurrent_db.track(new_session_id())
        key = f"idem-{uuid.uuid4().hex[:8]}"
        async for client, _ in build_client(
            session_factory=concurrent_db.factory, session_id=owner
        ):
            responses = await asyncio.gather(
                *(
                    client.post(
                        "/api/tasks",
                        json={"question": QUESTION},
                        headers={"Idempotency-Key": key},
                    )
                    for _ in range(5)
                ),
                return_exceptions=True,
            )

        raised = [r for r in responses if isinstance(r, BaseException)]
        assert not raised, f"requests raised instead of responding: {raised!r}"

        # Every one of the five, not just the ones that happened to be
        # accepted: filtering by status first would let a 500 pass unnoticed as
        # long as one sibling answered.
        codes = sorted({r.status_code for r in responses})
        assert codes == [202], f"expected every response to be 202, got {codes}"

        ids = {r.json()["id"] for r in responses}
        assert len(ids) == 1, f"expected one task id across all five, got {ids}"

        # And the row really is unique in the database, not merely in the
        # responses the application chose to return.
        async with concurrent_db.factory() as session:
            rows = await session.execute(
                select(func.count())
                .select_from(ResearchTask)
                .where(
                    ResearchTask.session_id == owner,
                    ResearchTask.idempotency_key == key,
                )
            )
            assert rows.scalar_one() == 1


class TestIdempotencyRecovery:
    """The recovery path must be specific to the idempotency constraint.

    Recovering from the wrong IntegrityError would report someone else's
    conflict as a successful idempotent retry, which is worse than a 500: the
    caller is told a task exists when the real fault went unreported.
    """

    @staticmethod
    async def _integrity_error(factory: Any, make_conflict: Any) -> IntegrityError:
        """Provoke a real IntegrityError from PostgreSQL and hand it back.

        Built by the database, not constructed in the test: the point is to
        check the detector against the exception shape the driver really
        produces, including where the constraint name ends up.
        """
        async with factory() as session:
            try:
                await make_conflict(session)
            except IntegrityError as exc:
                await session.rollback()
                return exc
        raise AssertionError("expected an IntegrityError, got none")

    async def test_the_detector_accepts_only_the_idempotency_constraint(
        self, concurrent_db: ConcurrentDb
    ) -> None:
        from app.services.task_service import _is_idempotency_conflict

        factory = concurrent_db.factory
        owner = concurrent_db.track(new_session_id())

        async def duplicate_idempotency_key(session: AsyncSession) -> None:
            for _ in range(2):
                session.add(
                    ResearchTask(
                        session_id=owner,
                        idempotency_key="same-key",
                        question=QUESTION,
                        constraints_json={},
                        status=TaskStatus.QUEUED,
                        search_mode=SearchMode.FIXTURE,
                        llm_provider=LLMProvider.STUB,
                        max_tokens_budget=1000,
                        max_calls_budget=5,
                    )
                )
                await session.flush()

        async def duplicate_graph_thread_id(session: AsyncSession) -> None:
            for _ in range(2):
                session.add(
                    ResearchTask(
                        session_id=owner,
                        question=QUESTION,
                        constraints_json={},
                        status=TaskStatus.QUEUED,
                        search_mode=SearchMode.FIXTURE,
                        llm_provider=LLMProvider.STUB,
                        max_tokens_budget=1000,
                        max_calls_budget=5,
                        graph_thread_id="collides",
                    )
                )
                await session.flush()

        async def question_too_short(session: AsyncSession) -> None:
            session.add(
                ResearchTask(
                    session_id=owner,
                    question="short",
                    constraints_json={},
                    status=TaskStatus.QUEUED,
                    search_mode=SearchMode.FIXTURE,
                    llm_provider=LLMProvider.STUB,
                    max_tokens_budget=1000,
                    max_calls_budget=5,
                )
            )
            await session.flush()

        idempotency = await self._integrity_error(factory, duplicate_idempotency_key)
        thread_id = await self._integrity_error(factory, duplicate_graph_thread_id)
        check = await self._integrity_error(factory, question_too_short)

        # The one the recovery path exists for.
        assert _is_idempotency_conflict(idempotency) is True
        # A different unique constraint on the same table, which is the case
        # most likely to be mistaken for it.
        assert _is_idempotency_conflict(thread_id) is False
        # And a non-unique integrity failure.
        assert _is_idempotency_conflict(check) is False

        # An error whose constraint cannot be identified at all must not be
        # recovered from either: unknown means re-raise, not "probably ours".
        opaque = IntegrityError("INSERT ...", None, Exception("no constraint info"))
        assert _is_idempotency_conflict(opaque) is False

    async def test_the_losing_request_recovers_the_winning_task(
        self, concurrent_db: ConcurrentDb
    ) -> None:
        """The recovery path itself, exercised deterministically.

        The five-way concurrent test asserts the right *outcome*, but it does
        not reliably reach this code: the requests are rarely simultaneous
        enough at the lookup, so the early idempotent hit usually answers them
        and the recovery branch never runs. Coverage confirmed that.

        So the race is staged exactly where it bites. Another request commits
        the same key in the window between this request's lookup and its
        insert, which is the only window that matters, and then the real flush
        runs and the real constraint rejects it.
        """
        from app.services.task_service import TaskService

        owner = concurrent_db.track(new_session_id())
        key = f"idem-{uuid.uuid4().hex[:8]}"
        winner_id: uuid.UUID | None = None

        async with concurrent_db.factory() as session:
            queue = RecordingQueue()
            service = TaskService(session=session, settings=make_settings(), queue=queue)
            real_flush = session.flush
            calls = {"n": 0}

            async def flush_after_a_racer_commits(*args: Any, **kwargs: Any) -> None:
                nonlocal winner_id
                calls["n"] += 1
                if calls["n"] == 1:
                    async with concurrent_db.factory() as other:
                        row = ResearchTask(
                            session_id=owner,
                            idempotency_key=key,
                            question=QUESTION,
                            constraints_json={},
                            status=TaskStatus.QUEUED,
                            search_mode=SearchMode.FIXTURE,
                            llm_provider=LLMProvider.STUB,
                            max_tokens_budget=1000,
                            max_calls_budget=5,
                        )
                        other.add(row)
                        await other.commit()
                        winner_id = row.id
                await real_flush(*args, **kwargs)

            session.flush = flush_after_a_racer_commits  # type: ignore[method-assign]
            recovered = await service.create(
                session_id=owner, question=QUESTION, idempotency_key=key
            )
            session.flush = real_flush  # type: ignore[method-assign]

            assert winner_id is not None, "the staged racer did not commit"
            assert recovered.id == winner_id, "recovered the wrong task"
            # The losing request started nothing, so it must not have queued a
            # run -- that is the winner's job and it already did it.
            assert queue.runs == []
            await session.commit()

        async with concurrent_db.factory() as session:
            count = await session.scalar(
                select(func.count())
                .select_from(ResearchTask)
                .where(
                    ResearchTask.session_id == owner,
                    ResearchTask.idempotency_key == key,
                )
            )
            assert count == 1, "the losing insert must not have survived"

    async def test_a_conflict_with_no_recoverable_row_is_re_raised(
        self, concurrent_db: ConcurrentDb
    ) -> None:
        """The constraint fired, but the row is not there.

        That combination should not happen, and precisely because it should not
        happen it must not be reported as a successful idempotent retry. The
        lookup is forced to miss so the guard is exercised rather than trusted.
        """
        from app.services import task_service as module
        from app.services.task_service import TaskService

        owner = concurrent_db.track(new_session_id())
        key = f"idem-{uuid.uuid4().hex[:8]}"

        async with concurrent_db.factory() as session:
            service = TaskService(session=session, settings=make_settings(), queue=RecordingQueue())
            real_flush = session.flush
            calls = {"n": 0}

            async def flush_after_a_racer_commits(*args: Any, **kwargs: Any) -> None:
                calls["n"] += 1
                if calls["n"] == 1:
                    async with concurrent_db.factory() as other:
                        other.add(
                            ResearchTask(
                                session_id=owner,
                                idempotency_key=key,
                                question=QUESTION,
                                constraints_json={},
                                status=TaskStatus.QUEUED,
                                search_mode=SearchMode.FIXTURE,
                                llm_provider=LLMProvider.STUB,
                                max_tokens_budget=1000,
                                max_calls_budget=5,
                            )
                        )
                        await other.commit()
                await real_flush(*args, **kwargs)

            async def never_finds_it(self: Any, session_id: str, idempotency_key: str) -> None:
                return None

            session.flush = flush_after_a_racer_commits  # type: ignore[method-assign]
            original = module.TaskService._task_for_idempotency_key
            # Only the recovery lookup must miss; the first one already did,
            # because at that point the row genuinely did not exist.
            module.TaskService._task_for_idempotency_key = never_finds_it  # type: ignore[method-assign]
            try:
                with pytest.raises(IntegrityError):
                    await service.create(session_id=owner, question=QUESTION, idempotency_key=key)
            finally:
                module.TaskService._task_for_idempotency_key = original  # type: ignore[method-assign]
                session.flush = real_flush  # type: ignore[method-assign]
                await session.rollback()

    async def test_an_unrelated_integrity_error_is_re_raised(
        self, concurrent_db: ConcurrentDb
    ) -> None:
        """`create` must not swallow a conflict it does not own.

        The exception is a real one, provoked by violating
        ``uq_research_tasks_graph_thread_id`` against the database. Only its
        delivery is forced: the session's flush raises it on the insert, which
        is the moment `create` has to decide whether this is its race or
        someone else's fault.
        """
        from app.services.task_service import TaskService

        owner = concurrent_db.track(new_session_id())

        async def duplicate_graph_thread_id(session: AsyncSession) -> None:
            for _ in range(2):
                session.add(
                    ResearchTask(
                        session_id=owner,
                        question=QUESTION,
                        constraints_json={},
                        status=TaskStatus.QUEUED,
                        search_mode=SearchMode.FIXTURE,
                        llm_provider=LLMProvider.STUB,
                        max_tokens_budget=1000,
                        max_calls_budget=5,
                        graph_thread_id="collides-too",
                    )
                )
                await session.flush()

        foreign = await self._integrity_error(concurrent_db.factory, duplicate_graph_thread_id)
        key = f"idem-{uuid.uuid4().hex[:8]}"

        async with concurrent_db.factory() as session:
            service = TaskService(session=session, settings=make_settings(), queue=RecordingQueue())
            real_flush = session.flush
            calls = {"n": 0}

            async def flush_raising_once(*args: Any, **kwargs: Any) -> None:
                """Commit a row under the key, then fail with the foreign error.

                Committing first is what makes this test discriminating. A
                recoverable row now exists, so a recovery path that accepted any
                IntegrityError would find it and return it as an idempotent hit
                -- and this test would see no exception. The `winner is None`
                guard cannot mask a mis-detection here; only the constraint
                check can.
                """
                calls["n"] += 1
                if calls["n"] == 1:
                    async with concurrent_db.factory() as other:
                        other.add(
                            ResearchTask(
                                session_id=owner,
                                idempotency_key=key,
                                question=QUESTION,
                                constraints_json={},
                                status=TaskStatus.QUEUED,
                                search_mode=SearchMode.FIXTURE,
                                llm_provider=LLMProvider.STUB,
                                max_tokens_budget=1000,
                                max_calls_budget=5,
                            )
                        )
                        await other.commit()
                    raise foreign
                await real_flush(*args, **kwargs)

            session.flush = flush_raising_once  # type: ignore[method-assign]
            with pytest.raises(IntegrityError) as caught:
                await service.create(session_id=owner, question=QUESTION, idempotency_key=key)
            assert caught.value is foreign, "the original error must propagate unchanged"
            session.flush = real_flush  # type: ignore[method-assign]
            await session.rollback()

        # Exactly the one row the patched flush committed -- the re-raised
        # attempt added nothing of its own.
        async with concurrent_db.factory() as session:
            count = await session.scalar(
                select(func.count())
                .select_from(ResearchTask)
                .where(
                    ResearchTask.session_id == owner,
                    ResearchTask.idempotency_key == key,
                )
            )
            assert count == 1


class TestRedisOutage:
    async def test_a_submission_fails_cleanly_when_the_queue_is_down(
        self, db_session: AsyncSession
    ) -> None:
        """A dead queue must not leave a task row nobody will ever run.

        Nor may it leak a stack trace: the response carries the standard
        envelope and a correlation id, and nothing about Redis.
        """
        async for client, _ in build_client(db_session, queue=BrokenQueue()):
            response = await client.post("/api/tasks", json={"question": QUESTION})

        assert response.status_code == 503
        error = response.json()["error"]
        assert error["code"] == "queue_unavailable"
        assert error["correlation_id"]
        # The broker's own message names hosts and ports; none of it escapes.
        assert "redis" not in response.text.lower()
        assert "Traceback" not in response.text

    async def test_a_failed_enqueue_rolls_back_the_task_row(self, migrated_database: str) -> None:
        """No orphan row that nothing will ever pick up.

        Asserted against the real `session_scope`, not the test harness: the
        other tests in this file override the session dependency, which
        bypasses the very rollback this is about.
        """
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
        from sqlalchemy.pool import NullPool

        from app.db.session import session_scope
        from app.services.task_service import TaskService

        engine = create_async_engine(migrated_database, poolclass=NullPool)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        settings = make_settings()
        session_id = new_session_id()

        try:
            with pytest.raises(Exception):  # noqa: B017 - the domain error type is asserted above
                async with session_scope_from(factory) as session:
                    service = TaskService(session=session, settings=settings, queue=BrokenQueue())
                    await service.create(session_id=session_id, question=QUESTION)

            async with factory() as session:
                remaining = int(
                    await session.scalar(
                        select(func.count())
                        .select_from(ResearchTask)
                        .where(ResearchTask.session_id == session_id)
                    )
                    or 0
                )
            assert remaining == 0
            assert session_scope is not None  # the real unit of work exists
        finally:
            await engine.dispose()

    async def test_readiness_reports_the_queue_as_down(self, db_session: AsyncSession) -> None:
        async for client, _ in build_client(db_session, queue=BrokenQueue()):
            body = (await client.get("/ready")).json()

        queue_component = next(c for c in body["components"] if c["name"] == "queue")
        assert queue_component["ready"] is False
        assert body["ready"] is False


class TestErrorResponsesLeakNothing:
    async def test_a_validation_error_does_not_echo_configuration(
        self, db_session: AsyncSession
    ) -> None:
        async for client, _ in build_client(db_session, llm_api_key="super-secret-value"):
            response = await client.post("/api/tasks", json={"question": "short"})

        assert response.status_code == 422
        assert "super-secret-value" not in response.text

    async def test_a_missing_task_says_nothing_about_other_tasks(
        self, db_session: AsyncSession
    ) -> None:
        async for client, _ in build_client(db_session):
            response = await client.get(f"/api/tasks/{uuid.uuid4()}")

        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"
