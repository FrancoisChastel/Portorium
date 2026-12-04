from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from portorium.rules import lifecycle, service
from portorium.rules.schemas import RuleContent
from tests.factories import declaration
from tests.support import rule_payload

NOW = datetime(2026, 6, 15, 12, 0, tzinfo=UTC)


def _content(**overrides: Any) -> RuleContent:
    window = {
        "valid_from": (NOW - timedelta(days=30)).isoformat(),
        "valid_until": (NOW + timedelta(days=30)).isoformat(),
    }
    return RuleContent.model_validate(rule_payload(**(window | overrides)))


def _published(session: Session, **overrides: Any) -> str:
    rule = service.create_rule(session, _content(**overrides), "author")
    lifecycle.submit(session, rule.rule_id, 1, "author")
    lifecycle.approve(session, rule.rule_id, 1, "approver", None)
    return rule.rule_id


def _effective_ids(session: Session, at: datetime = NOW, **declared: Any) -> set[str]:
    return {rule.rule_id for rule in service.effective_rules(session, declaration(**declared), at)}


def test_only_active_versions_are_effective(session: Session) -> None:
    active = _published(session)
    paused = _published(session)
    retired = _published(session)
    draft = service.create_rule(session, _content(), "author").rule_id
    in_review = service.create_rule(session, _content(), "author").rule_id
    lifecycle.submit(session, in_review, 1, "author")
    lifecycle.pause(session, paused, 1, "approver", "noise")
    lifecycle.retire(session, retired, 1, "approver", "obsolete")

    effective = _effective_ids(session)

    assert effective == {active}
    assert draft not in effective


def test_superseded_version_is_replaced_by_its_successor(session: Session) -> None:
    rule_id = _published(session, title="First")
    service.create_version(session, rule_id, _content(title="Second"), "author")
    lifecycle.submit(session, rule_id, 2, "author")
    lifecycle.approve(session, rule_id, 2, "approver", None)

    effective = service.effective_rules(session, declaration(), NOW)

    assert [(rule.rule_id, rule.version, rule.title) for rule in effective] == [
        (rule_id, 2, "Second")
    ]


def test_validity_window_includes_its_start_and_excludes_its_end(session: Session) -> None:
    start, end = NOW - timedelta(days=1), NOW + timedelta(days=1)
    rule_id = _published(session, valid_from=start.isoformat(), valid_until=end.isoformat())
    just_before_end = end - timedelta(microseconds=1)

    assert _effective_ids(session, at=start - timedelta(microseconds=1)) == set()
    assert _effective_ids(session, at=start) == {rule_id}
    assert _effective_ids(session, at=just_before_end) == {rule_id}
    assert _effective_ids(session, at=end) == set()


def test_window_is_compared_as_an_instant_whatever_the_offset(session: Session) -> None:
    rule_id = _published(
        session,
        valid_from="2026-06-15T14:00:00+03:00",
        valid_until="2026-06-16T14:00:00+03:00",
    )

    assert _effective_ids(session, at=datetime(2026, 6, 15, 10, 59, tzinfo=UTC)) == set()
    assert _effective_ids(session, at=datetime(2026, 6, 15, 11, 0, tzinfo=UTC)) == {rule_id}


def test_mandatory_rule_without_expiry_stays_effective(session: Session) -> None:
    rule_id = _published(session, mandatory=True, valid_until=None)

    assert _effective_ids(session, at=NOW + timedelta(days=3650)) == {rule_id}


def test_scopes_restrict_a_rule_to_listed_offices_and_flows(session: Session) -> None:
    everywhere = _published(session)
    one_office = _published(session, scope_offices=["MBA"])
    exports = _published(session, scope_flows=["export", "transit"])
    both = _published(session, scope_offices=["NBO"], scope_flows=["import"])

    assert _effective_ids(session, office="NBO", flow="import") == {everywhere, both}
    assert _effective_ids(session, office="MBA", flow="export") == {
        everywhere,
        one_office,
        exports,
    }


def test_effective_rule_carries_what_the_engine_needs(session: Session) -> None:
    rule_id = _published(session, channel="red", control_type="physical", mandatory=True)

    (rule,) = service.effective_rules(session, declaration(), NOW)

    assert (rule.rule_id, rule.version) == (rule_id, 1)
    assert (rule.channel, rule.control_type, rule.mandatory) == ("red", "physical", True)
    assert rule.expression.type == "comparison"
