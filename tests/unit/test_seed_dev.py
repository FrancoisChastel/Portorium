"""The development seed behind ``make dev``: a findings list in force and a draft to review."""

from __future__ import annotations

from typing import Any

from seed_dev import APPROVER, WRITER, add_another_draft, documents, seed
from sqlalchemy.orm import Session

from portorium.outcomes import taxonomy_service as service


def _statuses(session: Session) -> list[tuple[int, str, str]]:
    versions, _ = service.list_taxonomies(session, 50, 0)
    return [(item.version, item.status, item.created_by) for item in reversed(versions)]


def _types(document: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {kind["code"]: kind for kind in document["types"]}


def test_seed_puts_the_example_in_force_and_leaves_a_draft_by_the_same_author(
    session: Session,
) -> None:
    seed(session)

    assert _statuses(session) == [(1, "active", WRITER), (2, "draft", WRITER)]
    active = service.active_taxonomy(session)
    assert active is not None
    assert active.reviewed_by == APPROVER


def test_the_draft_differs_by_three_small_visible_changes() -> None:
    first, second = (document.model_dump(mode="json") for document in documents())
    before, after = _types(first), _types(second)

    changed = sorted(code for code in after if after[code] != before[code])

    assert changed == ["ORG.001", "QTY.001", "VAL.001"]
    assert after["VAL.001"]["label"] != before["VAL.001"]["label"]
    assert after["VAL.001"]["label"]["en"] == before["VAL.001"]["label"]["en"]
    words = after["ORG.001"]["keywords"]["en"]
    assert words == [*before["ORG.001"]["keywords"]["en"], "transhipment"]
    added = [item for item in after["QTY.001"]["fields"] if item not in before["QTY.001"]["fields"]]
    assert [(item["name"], item["required"]) for item in added] == [("container_number", False)]


def test_seeding_twice_changes_nothing(session: Session) -> None:
    seed(session)

    message = seed(session)

    assert "already" in message
    assert len(_statuses(session)) == 2


def test_another_draft_is_only_added_when_none_waits(session: Session) -> None:
    seed(session)

    assert "waiting" in add_another_draft(session)
    assert len(_statuses(session)) == 2


def test_another_draft_always_differs_from_the_version_in_force(session: Session) -> None:
    first, second = (document.model_dump(mode="json") for document in documents())
    seed(session)
    service.approve_taxonomy(session, 2, APPROVER, None)

    add_another_draft(session)
    service.approve_taxonomy(session, 3, APPROVER, None)
    add_another_draft(session)

    assert service.get_taxonomy(session, 3).document == first
    assert service.get_taxonomy(session, 4).document == second
    assert _statuses(session)[-1] == (4, "draft", WRITER)
