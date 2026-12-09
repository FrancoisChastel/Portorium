"""Statistics under a standing control (ADR 0015).

A standing holds an amended version at a lower version's control. It is not a flag: rules and
thresholds flag the versions they hit, so a version held only by its standing flags nothing. The
monitor tells a random check from a targeted inspection by every version up to the one inspected,
whose reasons the officer saw, not by the version followed, which a standing may hold.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from portorium.db import utcnow
from portorium.inspections.lists import policies
from portorium.statistics.flags import rule_hits, rule_keys
from portorium.statistics.inspected import first_reports
from portorium.statistics.units import Flag, RuleKey
from tests.factories import line
from tests.inspections_support import OFFICER, decide, in_force
from tests.reports_support import ready, signed
from tests.statistics_support import inspect
from tests.support import data

ELECTRONICS = [line(1, hs_code="85171300")]
"""A line the rule of ``in_force`` does not flag."""
IMPORTS_DRAWN = {
    "default_rate": 0.0,
    "rates": {"NBO:import": 1.0},
    "channel": "orange",
    "control_type": "documentary",
}


def _today() -> tuple[datetime, datetime]:
    now = utcnow()
    return now - timedelta(days=1), now + timedelta(seconds=1)


def test_a_version_held_only_by_its_standing_flags_nothing(client: TestClient, db: Session) -> None:
    rule = in_force(client)
    decide(client, declaration_id="D-1")
    held = decide(client, declaration_id="D-1", version=2, line_items=ELECTRONICS)

    keys = rule_keys(db, utcnow())
    flags = rule_hits(db, utcnow(), keys, policies(db))

    key = RuleKey(rule["rule_id"], rule["version"])
    assert (held["channel"], held["control_type"]) == ("orange", "documentary")
    assert flags["D-1"] == {key: Flag(1, "NBO:import", "orange", "documentary")}
    assert dict(keys[key].flagged) == {"NBO:import": 1}
    assert dict(keys[key].evaluated) == {"NBO:import": 2}


def test_a_declaration_amended_out_of_a_rule_is_still_a_targeted_inspection(
    client: TestClient, db: Session
) -> None:
    in_force(client)
    decide(client, declaration_id="D-1")
    held = decide(client, declaration_id="D-1", version=2, line_items=ELECTRONICS)
    inspect(client, held["id"])

    (inspected,) = first_reports(db, *_today())

    assert inspected.kind == "targeted"


def test_a_drawn_declaration_amended_out_of_its_segment_is_still_a_random_check(
    client: TestClient, db: Session
) -> None:
    in_force(client, random=IMPORTS_DRAWN)
    decide(client, declaration_id="D-1", line_items=ELECTRONICS)
    held = decide(client, declaration_id="D-1", version=2, flow="export", line_items=ELECTRONICS)
    inspect(client, held["id"])

    (inspected,) = first_reports(db, *_today())

    assert inspected.kind == "random"


def test_a_drawn_declaration_then_amended_into_a_rule_is_a_targeted_inspection(
    client: TestClient, db: Session
) -> None:
    """The officer was shown the rule that fired on version 2."""
    in_force(client, random=IMPORTS_DRAWN)
    decide(client, declaration_id="D-1", line_items=ELECTRONICS)
    flagged = decide(client, declaration_id="D-1", version=2)
    inspect(client, flagged["id"])

    (inspected,) = first_reports(db, *_today())

    assert inspected.kind == "targeted"


def test_a_version_decided_after_the_inspection_opened_does_not_change_its_kind(
    client: TestClient, db: Session
) -> None:
    in_force(client, random=IMPORTS_DRAWN)
    first = decide(client, declaration_id="D-1", line_items=ELECTRONICS)
    draft = data(
        client.post(
            f"/v1/decisions/{first['id']}/inspection",
            json={"reason": "supervisor_instruction"},
            headers=OFFICER,
        )
    )
    decide(client, declaration_id="D-1", version=2)
    signed(client, ready(client, draft))

    (inspected,) = first_reports(db, *_today())

    assert inspected.kind == "random"
