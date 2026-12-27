"""The API owns the embedded worker until its jobs finish."""

import secrets
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import anyio
import pytest

from app import main as api
from app.core.config import Settings
from app.workers import embedded
from app.workers.runner import PeriodicJob

pytestmark = pytest.mark.anyio


@pytest.fixture
def runtime(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    events: list[str] = []

    async def dispose() -> None:
        events.append("dispose")

    engine = SimpleNamespace(dispose=AsyncMock(side_effect=dispose))
    lock_engine = SimpleNamespace(dispose=AsyncMock(side_effect=dispose))
    redis = SimpleNamespace(aclose=AsyncMock(side_effect=dispose))
    clients = SimpleNamespace(tms=object(), llm=object(), tenants=object())
    sessions = object()

    @asynccontextmanager
    async def open_clients(*args: object) -> AsyncIterator[SimpleNamespace]:
        events.append("clients_open")
        try:
            yield clients
        finally:
            events.append("clients_closed")

    jobs = [PeriodicJob("test", 60, AsyncMock())]
    build_jobs = MagicMock(return_value=jobs)
    build_conversations = MagicMock(return_value=object())
    monkeypatch.setattr(api, "create_db_engine", lambda _: engine)
    monkeypatch.setattr(api, "create_lock_engine", lambda _: lock_engine)
    monkeypatch.setattr(api, "create_redis_client", lambda _: redis)
    monkeypatch.setattr(api, "create_session_factory", lambda _: sessions)
    monkeypatch.setattr(api, "open_runtime_clients", open_clients)
    monkeypatch.setattr(api, "build_jobs", build_jobs)
    monkeypatch.setattr(api, "build_conversation_service", build_conversations)
    return SimpleNamespace(
        events=events,
        clients=clients,
        sessions=sessions,
        lock_engine=lock_engine,
        jobs=jobs,
        build_jobs=build_jobs,
        build_conversations=build_conversations,
    )


async def test_embedded_worker_shares_clients_and_drains_before_cleanup(
    runtime: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    make_settings: Callable[..., Settings],
) -> None:
    started, stopping, release, closed = (anyio.Event() for _ in range(4))

    async def run_jobs(jobs: object, lock_engine: object, stop: anyio.Event) -> None:
        assert jobs is runtime.jobs and lock_engine is runtime.lock_engine
        started.set()
        await stop.wait()
        stopping.set()
        await release.wait()
        runtime.events.append("jobs_finished")

    monkeypatch.setattr(embedded, "run_jobs", run_jobs)
    app = api.create_app(
        make_settings(enable_embedded_worker=True, tms_api_key=secrets.token_urlsafe(24))
    )

    async def run_lifespan() -> None:
        async with app.router.lifespan_context(app):
            await started.wait()
        closed.set()

    async with anyio.create_task_group() as tasks:
        tasks.start_soon(run_lifespan)
        await stopping.wait()
        assert "clients_closed" not in runtime.events
        assert not closed.is_set()
        release.set()
        await closed.wait()

    assert runtime.events.index("jobs_finished") < runtime.events.index("clients_closed")
    assert runtime.events.index("clients_closed") < runtime.events.index("dispose")
    for builder in (runtime.build_jobs, runtime.build_conversations):
        kwargs = builder.call_args.kwargs
        assert kwargs["sessions"] is runtime.sessions
        assert kwargs["lock_engine"] is runtime.lock_engine
        assert kwargs["tms"] is runtime.clients.tms
        assert kwargs["llm"] is runtime.clients.llm
        assert kwargs["tenants"] is runtime.clients.tenants


async def test_disabled_worker_never_starts(
    runtime: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    make_settings: Callable[..., Settings],
) -> None:
    run = AsyncMock()
    monkeypatch.setattr(embedded, "run_jobs", run)
    app = api.create_app(make_settings(tms_api_key=secrets.token_urlsafe(24)))
    async with app.router.lifespan_context(app):
        assert app.state.conversations is not None
    runtime.build_jobs.assert_not_called()
    run.assert_not_awaited()
    assert "clients_closed" in runtime.events


async def test_enabled_worker_requires_tms_configuration(
    runtime: SimpleNamespace, make_settings: Callable[..., Settings]
) -> None:
    app = api.create_app(make_settings(enable_embedded_worker=True))
    with pytest.raises(RuntimeError, match="requires TMS_API_KEY"):
        async with app.router.lifespan_context(app):
            pytest.fail("startup should have failed")
    assert runtime.events == []


async def test_api_without_tms_still_starts_when_worker_is_disabled(
    runtime: SimpleNamespace, make_settings: Callable[..., Settings]
) -> None:
    app = api.create_app(make_settings())
    async with app.router.lifespan_context(app):
        assert app.state.conversations is None
    runtime.build_jobs.assert_not_called()
    assert "clients_open" not in runtime.events
