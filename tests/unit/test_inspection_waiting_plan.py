"""On PostgreSQL, the waiting list reads indexes that leave out decisions without control."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from portorium.inspections.lists import _waiting
from tests.factories import policy
from tests.support import ON_POSTGRES, POSTGRES_ONLY_REASON

pytestmark = pytest.mark.skipif(not ON_POSTGRES, reason=POSTGRES_ONLY_REASON)


@pytest.mark.parametrize(
    ("office", "index"),
    [("NBO", "ix_decisions_controlled_office"), (None, "ix_decisions_controlled")],
    ids=["one-office", "every-office"],
)
def test_the_waiting_query_can_use_its_index(
    engine: Engine, office: str | None, index: str
) -> None:
    with Session(engine) as session:
        statement = _waiting(session, {1: policy()}, office).limit(50)
        compiled = statement.compile(dialect=engine.dialect, compile_kwargs={"literal_binds": True})
        session.execute(text("SET LOCAL enable_seqscan = off"))
        plan = "\n".join(session.execute(text(f"EXPLAIN {compiled}")).scalars())

    assert index in plan
