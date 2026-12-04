from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest
from sqlalchemy import Integer, select
from sqlalchemy.exc import StatementError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from portorium.db import JSONType, UTCDateTime, create_db_engine, driver_url, ping, utcnow


class _Scratch(DeclarativeBase):
    pass


class _Row(_Scratch):
    __tablename__ = "scratch"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    at: Mapped[datetime] = mapped_column(UTCDateTime)
    payload: Mapped[dict[str, object]] = mapped_column(JSONType)


def _session() -> Session:
    engine = create_db_engine("sqlite://")
    _Scratch.metadata.create_all(engine)
    return Session(engine)


def test_timestamps_come_back_timezone_aware_in_utc() -> None:
    nairobi = timezone(timedelta(hours=3))
    moment = datetime(2026, 6, 15, 12, 30, tzinfo=nairobi)
    with _session() as session:
        session.add(_Row(id=1, at=moment, payload={"k": [1, "a"]}))
        session.commit()
        session.expire_all()

        row = session.execute(select(_Row)).scalar_one()

    assert row.at == moment
    assert row.at.tzinfo is UTC
    assert row.payload == {"k": [1, "a"]}


def test_naive_timestamps_are_refused() -> None:
    with _session() as session:
        session.add(_Row(id=1, at=datetime(2026, 6, 15, 12, 30), payload={}))  # noqa: DTZ001

        with pytest.raises(StatementError):
            session.flush()


def test_utcnow_is_timezone_aware() -> None:
    assert utcnow().tzinfo is UTC


def test_plain_postgresql_urls_use_the_installed_driver() -> None:
    assert driver_url("postgresql://u@h/db") == "postgresql+psycopg://u@h/db"
    assert driver_url("postgresql+psycopg://u@h/db") == "postgresql+psycopg://u@h/db"
    assert driver_url("sqlite://") == "sqlite://"


def test_ping_reports_whether_the_database_answers() -> None:
    assert ping(create_db_engine("sqlite://")) is True
    assert ping(create_db_engine("sqlite:////nonexistent-dir/portorium/x.db")) is False
