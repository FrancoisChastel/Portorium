"""What the statistics read from the decision index and the signed reports, as of a time."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from portorium.db import utcnow
from portorium.reports.orm import InspectionReport
from portorium.statistics.flags import rule_flags
from portorium.statistics.inspected import first_reports
from portorium.statistics.queries import latest_reports
from portorium.statistics.units import Flag, Report, RuleKey
from tests.inspections_support import OFFICER, decide, in_force
from tests.reports_support import ready, revise, signed, write
from tests.statistics_support import ANALYST, inspect
from tests.support import data, error, tampering


def test_a_report_is_material_only_for_an_infraction_of_medium_or_high_severity(
    client: TestClient, db: Session
) -> None:
    in_force(client)
    inspect(client, decide(client, declaration_id="D-HIGH")["id"], irregular=True)
    inspect(client, decide(client, declaration_id="D-LOW")["id"], irregular=True, severity="low")
    inspect(client, decide(client, declaration_id="D-CLEAN")["id"])

    reports = latest_reports(db, utcnow())

    assert reports == {
        "D-HIGH": Report(1, "irregularity", "documentary", material=True),
        "D-LOW": Report(1, "irregularity", "documentary", material=False),
        "D-CLEAN": Report(1, "compliant", "documentary", material=False),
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

    facts = rule_flags(db, utcnow())

    key = RuleKey(rule["rule_id"], rule["version"])
    assert facts.by_declaration["D-1"] == {key: Flag(1, "NBO:import", "orange", "documentary")}
    assert dict(facts.keys[key].flagged) == {"NBO:import": 1, "NBO:export": 1}
    assert dict(facts.keys[key].evaluated) == {"NBO:import": 1, "NBO:export": 1}
    assert facts.keys[key].default_channels == {"green"}


def test_the_monitor_reads_how_each_first_report_was_opened_timed_and_completed(
    client: TestClient, db: Session
) -> None:
    in_force(client)
    decision = decide(client)
    inspect(client, decision["id"])

    (inspected,) = first_reports(db, utcnow(), None)

    assert inspected.office == "NBO"
    assert inspected.officer == "officer-flo"
    assert (inspected.random, inspected.direct, inspected.captured) == (False, True, True)
    assert inspected.waiting_seconds is not None
    assert inspected.waiting_seconds >= 0
    assert (inspected.checklist_share, inspected.complete) == (0.0, False)


def test_a_report_whose_findings_do_not_read_is_named(client: TestClient, db: Session) -> None:
    in_force(client)
    report = inspect(client, decide(client)["id"])
    row = db.get(InspectionReport, report["id"])
    assert row is not None
    with tampering(db):
        draft = row.frozen_inputs["draft"] | {"findings": "not a list"}
        row.frozen_inputs = row.frozen_inputs | {"draft": draft}

    refused = client.get("/v1/performance/rules", headers=ANALYST)
    monitor = client.get("/v1/performance/random-quality", headers=ANALYST)

    assert (refused.status_code, error(refused)["code"]) == (409, "report_unreadable")
    assert error(refused)["details"] == {"report_id": report["id"]}
    assert error(monitor)["code"] == "report_unreadable"


def test_an_inspection_opened_with_start_next_is_not_direct(
    client: TestClient, db: Session
) -> None:
    in_force(client)
    decide(client)
    started = data(client.post("/v1/inspections/next", headers=OFFICER))
    signed(client, ready(client, started))

    (inspected,) = first_reports(db, utcnow(), None)

    assert inspected.direct is False
