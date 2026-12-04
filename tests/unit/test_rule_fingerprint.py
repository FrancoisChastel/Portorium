from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import pytest

from portorium.rules.service import content_fingerprint
from tests.factories import comparison
from tests.support import rule_row

BASE: dict[str, Any] = {
    "legal_basis": "Art. 1",
    "valid_from": datetime(2026, 1, 1, tzinfo=UTC),
    "valid_until": None,
}


def _fingerprint(**overrides: Any) -> str:
    return content_fingerprint(rule_row(1, "draft", **(BASE | overrides)))


def test_fingerprint_is_stable_for_the_same_content() -> None:
    assert _fingerprint() == _fingerprint()
    assert len(_fingerprint()) == 64


@pytest.mark.parametrize(
    "change",
    [
        {"expression": comparison("hs.chapter", "equals", "65")},
        {"expression": comparison("hs.chapter", "not_equals", "64")},
        {"expression": comparison("hs.heading", "equals", "64")},
        {"expression": {"type": "not", "child": comparison("hs.chapter", "equals", "64")}},
        {"title": "another"},
        {"hypothesis": "another"},
        {"channel": "red"},
        {"control_type": "physical"},
        {"mandatory": False},
        {"scope_offices": ["NBO"]},
        {"scope_flows": ["export"]},
        {"legal_basis": "Art. 2"},
        {"legal_basis": None},
        {"tags": ["x"]},
    ],
    ids=lambda change: next(iter(change)),
)
def test_fingerprint_changes_with_every_part_of_the_content(change: dict[str, Any]) -> None:
    assert _fingerprint(**change) != _fingerprint()


def test_fingerprint_covers_the_validity_window_as_an_instant() -> None:
    start = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    same_instant = start.astimezone(timezone(timedelta(hours=3)))
    window = {"valid_from": start, "valid_until": start + timedelta(days=30)}

    assert _fingerprint(**window) == _fingerprint(**(window | {"valid_from": same_instant}))
    later = window | {"valid_from": start + timedelta(seconds=1)}
    longer = window | {"valid_until": start + timedelta(days=31)}
    assert _fingerprint(**later) != _fingerprint(**window)
    assert _fingerprint(**longer) != _fingerprint(**window)


def test_fingerprint_ignores_who_wrote_it_and_where_it_is_in_its_lifecycle() -> None:
    draft = rule_row(1, "draft", **BASE)
    active = rule_row(1, "active", created_by="someone-else", review_comment="ok", **BASE)

    assert content_fingerprint(draft) == content_fingerprint(active)
