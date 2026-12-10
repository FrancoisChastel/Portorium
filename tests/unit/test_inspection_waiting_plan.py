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
    ("office", "indexes"),
    [
        # A declaration is at its latest version's office: the versions it waits since at the
        # office, and the held latest versions of those that moved there (migration 0009).
        ("NBO", {"ix_decisions_controlled_office", "ix_decisions_held_office"}),
        (None, {"ix_decisions_controlled"}),
    ],
    ids=["one-office", "every-office"],
)
def test_the_waiting_query_can_use_its_indexes(
    engine: Engine, office: str | None, indexes: set[str]
) -> None:
    with Session(engine) as session:
        statement = _waiting(session, {1: policy()}, office).limit(50)
        compiled = statement.compile(dialect=engine.dialect, compile_kwargs={"literal_binds": True})
        session.execute(text("SET LOCAL enable_seqscan = off"))
        plan = "\n".join(session.execute(text(f"EXPLAIN {compiled}")).scalars())

    assert {index for index in indexes if index in plan} == indexes
