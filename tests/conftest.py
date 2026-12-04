from __future__ import annotations

import logging
from collections.abc import Callable, Iterator

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

from portorium.audit.service import GENESIS_HASH
from portorium.db import create_db_engine
from portorium.main import create_app
from portorium.migrate import upgrade_to_head
from portorium.orm import Base
from portorium.settings import Settings
from tests.support import DATABASE_URL, TEST_DATABASE_URL, make_settings, set_triggers


def build_app(settings: Settings, http: httpx.Client | None = None) -> FastAPI:
    """The application with its schema in place.

    In-memory SQLite gets its tables here; PostgreSQL was migrated once for
    the whole test run by ``_schema``.
    """
    app = create_app(settings, http_client=http)
    if app.state.engine.dialect.name == "sqlite":
        Base.metadata.create_all(app.state.engine)
    return app


def _truncate_everything(engine: Engine) -> None:
    tables = ", ".join(table.name for table in Base.metadata.sorted_tables)
    with engine.begin() as connection:
        set_triggers(connection, enabled=False)
        connection.execute(text(f"TRUNCATE {tables} RESTART IDENTITY"))
        set_triggers(connection, enabled=True)
        # Back to the state the migration leaves: an empty chain with its head row.
        connection.execute(
            text("INSERT INTO audit_head (id, last_seq, last_hash) VALUES (1, 0, :genesis)"),
            {"genesis": GENESIS_HASH},
        )


@pytest.fixture(scope="session")
def _schema() -> Iterator[Engine | None]:
    """With ``PORTORIUM_TEST_DATABASE_URL`` set, migrate that PostgreSQL database once."""
    if TEST_DATABASE_URL is None:
        yield None
        return
    upgrade_to_head(TEST_DATABASE_URL)
    engine = create_db_engine(TEST_DATABASE_URL)
    yield engine
    engine.dispose()


@pytest.fixture(autouse=True)
def _clean_database(_schema: Engine | None) -> None:
    """Every test starts from empty tables, whichever database is in use."""
    if _schema is not None:
        _truncate_everything(_schema)


@pytest.fixture(autouse=True)
def _restore_root_logging() -> Iterator[None]:
    """Code under test may configure process-wide logging; undo it after each test."""
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)


@pytest.fixture
def engine() -> Iterator[Engine]:
    """A database for tests that do not go through HTTP."""
    engine = create_db_engine(DATABASE_URL)
    if engine.dialect.name == "sqlite":
        Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    with Session(engine, expire_on_commit=False) as session:
        yield session


@pytest.fixture
def settings() -> Settings:
    return make_settings()


class FakePluginHosts:
    """Plays the plugins the core calls. Register one handler per host name."""

    def __init__(self) -> None:
        self.handlers: dict[str, Callable[[httpx.Request], httpx.Response]] = {}
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.handlers[request.url.host](request)


@pytest.fixture
def plugin_hosts() -> FakePluginHosts:
    return FakePluginHosts()


@pytest.fixture
def app(settings: Settings, plugin_hosts: FakePluginHosts) -> FastAPI:
    http = httpx.Client(transport=httpx.MockTransport(plugin_hosts))
    return build_app(settings, http)


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as client:
        yield client


@pytest.fixture
def db(app: FastAPI) -> Iterator[Session]:
    """Direct access to the application's database, for tampering and inspection."""
    factory: sessionmaker[Session] = app.state.session_factory
    with factory() as session:
        yield session
