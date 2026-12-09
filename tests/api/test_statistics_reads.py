"""What the statistics read from the decision index and the signed reports, as of a time."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from portorium.db import utcnow
from portorium.errors import ReportUnreadable
from portorium.inspections.lists import policies
from portorium.reports.orm import InspectionReport
from portorium.statistics.flags import rule_hits, rule_keys
from portorium.statistics.inspected import first_reports
from portorium.statistics.queries import latest_reports, members
from portorium.statistics.units import Flag, Report, RuleKey
from tests.factories import comparison, line
from tests.inspections_support import OFFICER, decide, in_force
from tests.reports_support import ready, revise, signed, write
from tests.statistics_support import ANALYST, inspect
from tests.support import active_rule, data, error, tampering

DRAWN = {"default_rate": 1.0, "channel": "orange", "control_type": "documentary"}
"""Every declaration is a random check."""
ELECTRONICS = [line(1, hs_code="85171300")]
"""A line the rule of ``in_force`` does not flag."""


def _today() -> tuple[datetime, datetime]:
    now = utcnow()
    return now - timedelta(days=1), now + timedelta(seconds=1)


def test_a_material_irregularity_is_an_infraction_of_medium_or_high_severity(
    client: TestClient, db: Session
) -> None:
    in_force(client)
    inspect(client, decide(client, declaration_id="D-HIGH")["id"], irregular=True)
    inspect(client, decide(client, declaration_id="D-LOW")["id"], irregular=True, severity="low")
    inspect(client, decide(client, declaration_id="D-CLEAN")["id"])

    reports = latest_reports(db, utcnow())

    assert reports == {
        "D-HIGH": Report(1, "irregularity", "documentary", material_irregularity=True),
        "D-LOW": Report(1, "irregularity", "documentary", material_irregularity=False),
        "D-CLEAN": Report(1, "compliant", "documentary", material_irregularity=False),
    }


def test_the_latest_revision_is_the_outcome_from_its_signing_on(
    client: TestClient, db: Session
) -> None:
    in_force(client)
    first = inspect(client, decide(client)["id"])
    before = utcnow()
    draft: dict[str, Any] = data(revise(client, first))
    finding = {
        "type": "VAL.001",
        "line_no": 1,
        "fields": {"declared_value": "1", "found_value": "2"},
    }
    signed(client, write(client, draft, {"kind": "findings_added", "findings": [finding]}))

    assert latest_reports(db, before)["D-2026-000001"].result == "compliant"
    assert latest_reports(db, utcnow())["D-2026-000001"].result == "irregularity"


def test_a_rule_keeps_the_first_version_it_flagged_and_counts_every_version(
    client: TestClient, db: Session
) -> None:
    rule = in_force(client)
    decide(client, declaration_id="D-1")
    decide(client, declaration_id="D-1", version=2, flow="export")

    keys = rule_keys(db, utcnow())
    flags = rule_hits(db, utcnow(), keys, policies(db))

    key = RuleKey(rule["rule_id"], rule["version"])
    assert flags["D-1"] == {key: Flag(1, "NBO:import", "orange", "documentary")}
    assert dict(keys[key].flagged) == {"NBO:import": 1, "NBO:export": 1}
    assert dict(keys[key].evaluated) == {"NBO:import": 1, "NBO:export": 1}
    assert keys[key].default_channels == {"green"}
    assert len(keys[key].evaluated_in.rule_sets) == 1


def test_a_member_carries_its_random_control_type_and_every_version_decided(
    client: TestClient, db: Session
) -> None:
    in_force(client, random=DRAWN)
    decide(client, declaration_id="D-1", line_items=ELECTRONICS)
    decide(client, declaration_id="D-1", version=2, line_items=ELECTRONICS)

    (member,) = members(db, utcnow(), policies(db)).values()

    assert (member.version, member.random_control_type) == (1, "documentary")
    assert [decided.version for decided in member.decided] == [1, 2]


def test_the_monitor_reads_how_each_first_report_was_opened_timed_and_completed(
    client: TestClient, db: Session
) -> None:
    in_force(client)
    inspect(client, decide(client)["id"])

    (inspected,) = first_reports(db, *_today())

    assert inspected.office == "NBO"
    assert inspected.officer == "officer-flo"
    assert (inspected.kind, inspected.control_type) == ("targeted", "documentary")
    assert (inspected.direct, inspected.captured) == (True, True)
    assert inspected.waiting_seconds is not None
    assert inspected.waiting_seconds >= 0
    assert (inspected.checklist_share, inspected.complete) == (0.0, False)


def test_a_random_check_is_one_whose_officer_saw_no_reason(client: TestClient, db: Session) -> None:
    in_force(client, random=DRAWN)
    inspect(client, decide(client, declaration_id="D-NO-REASON", line_items=ELECTRONICS)["id"])
    inspect(client, decide(client, declaration_id="D-REASON")["id"])

    kinds = sorted(item.kind for item in first_reports(db, *_today()))

    assert kinds == ["random", "targeted"]


def test_a_drawn_declaration_whose_only_reason_asks_for_no_control_is_a_random_check(
    client: TestClient, db: Session
) -> None:
    """A rule on the default outcome puts its hit in the basis, but the baseline is still the
    default outcome: the declaration was inspected only because it was drawn."""
    in_force(client, random=DRAWN)
    active_rule(
        client,
        channel="green",
        control_type="none",
        title="Watch only",
        expression=comparison("hs.chapter", "equals", "85"),
    )
    inspect(client, decide(client, declaration_id="D-WATCHED", line_items=ELECTRONICS)["id"])

    (inspected,) = first_reports(db, *_today())

    assert inspected.kind == "random"


def test_a_drawn_declaration_sent_to_another_channel_without_a_control_is_a_random_check(
    client: TestClient, db: Session
) -> None:
    """A rule may recommend a channel other than the default with no control type. Such a
    baseline sends nothing to a control: the draw alone did."""
    in_force(client, random=DRAWN)
    active_rule(
        client,
        channel="orange",
        control_type="none",
        title="Route only",
        expression=comparison("hs.chapter", "equals", "85"),
    )
    inspect(client, decide(client, declaration_id="D-ROUTED", line_items=ELECTRONICS)["id"])

    (inspected,) = first_reports(db, *_today())

    assert inspected.kind == "random"


def test_a_report_whose_findings_do_not_read_is_named(client: TestClient, db: Session) -> None:
    in_force(client)
    report = inspect(client, decide(client)["id"])
    row = db.get(InspectionReport, report["id"])
    assert row is not None
    with tampering(db):
        draft = row.frozen_inputs["draft"] | {"findings": "not a list"}
        row.frozen_inputs = row.frozen_inputs | {"draft": draft}

    refused = client.get("/v1/performance/rules", headers=ANALYST)

    assert (refused.status_code, error(refused)["code"]) == (409, "report_unreadable")
    assert error(refused)["details"] == {"report_id": report["id"]}
    with pytest.raises(ReportUnreadable):
        first_reports(db, *_today())


def test_a_report_of_a_builder_whose_paths_are_unknown_is_refused(
    client: TestClient, db: Session
) -> None:
    in_force(client)
    report = inspect(client, decide(client)["id"])
    row = db.get(InspectionReport, report["id"])
    assert row is not None
    with tampering(db):
        row.report_builder_version = 3

    refused = client.get("/v1/performance/rules", headers=ANALYST)

    assert (refused.status_code, error(refused)["code"]) == (409, "report_unreadable")
    assert error(refused)["details"] == {"report_id": report["id"], "report_builder_version": 3}


def test_an_inspection_opened_with_start_next_is_not_direct(
    client: TestClient, db: Session
) -> None:
    in_force(client)
    decide(client)
    started = data(client.post("/v1/inspections/next", headers=OFFICER))
    signed(client, ready(client, started))

    (inspected,) = first_reports(db, *_today())

    assert inspected.direct is False
