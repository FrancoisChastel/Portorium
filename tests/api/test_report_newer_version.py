"""A declaration is inspected once, unless a version with a control outcome is decided after the
version its report inspected: that version is inspected as the next revision.

The new draft is opened on the latest version, follows the controlling decision and the taxonomy,
settings and policy in force, records ``opening.via: "newer_controlled_version"``, and supersedes
the declaration's last report once signed. Every other opening of a signed declaration is
``409 report_exists``.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from portorium.audit.orm import AuditEntry
from tests.factories import line
from tests.inspections_support import (
    OFFICER,
    OPENING,
    OTHER_OFFICER,
    decide,
    in_force,
    opened,
    uncontrolled,
)
from tests.reports_support import ready, signed
from tests.support import AUDITOR, data, error


@pytest.fixture
def first(client: TestClient) -> dict[str, Any]:
    """Version 1, given no control, inspected anyway and signed."""
    in_force(client)
    return signed(client, ready(client, opened(client, uncontrolled(client, "D-1")["id"])))


def _open(client: TestClient, decision_id: str) -> Any:
    return client.post(
        f"/v1/decisions/{decision_id}/inspection", json=OPENING, headers=OTHER_OFFICER
    )


def test_a_newer_controlled_version_is_inspected_as_the_next_revision(
    client: TestClient, first: dict[str, Any]
) -> None:
    controlled = decide(client, declaration_id="D-1", version=2)

    response = _open(client, controlled["id"])
    draft = data(response)

    assert response.status_code == 201
    assert (draft["revision"], draft["declaration_version"], draft["decision_id"]) == (
        2,
        2,
        controlled["id"],
    )
    assert draft["controlling_decision_id"] == controlled["id"]
    assert draft["revises"] == {
        "report_id": first["id"],
        "report_sha256": first["report_sha256"],
        "reason": None,
    }
    assert draft["opening"] == {
        "via": "newer_controlled_version",
        "reason": "supervisor_instruction",
        "note": None,
        "officer_initiated": False,
    }
    assert [check["reason"] for check in draft["draft"]["reason_checks"]] != []
    assert draft["draft"]["findings"] == []


def test_signing_it_supersedes_the_report_of_the_earlier_version(
    client: TestClient, first: dict[str, Any]
) -> None:
    controlled = decide(client, declaration_id="D-1", version=2)
    draft = data(_open(client, controlled["id"]))

    second = signed(client, ready(client, draft, OTHER_OFFICER), OTHER_OFFICER)
    again = _open(client, controlled["id"])

    assert (second["revision"], second["supersedes"], second["declaration_version"]) == (
        2,
        first["id"],
        2,
    )
    assert second["report"]["supersedes"] == {
        "report_id": first["id"],
        "report_sha256": first["report_sha256"],
        "reason": None,
    }
    verified = client.post(f"/v1/reports/{second['id']}/verify", headers=AUDITOR)
    assert data(verified)["status"] == "reproduced"
    assert error(again)["code"] == "report_exists"


def test_opening_it_is_audited_with_the_report_it_will_supersede(
    client: TestClient, db: Session, first: dict[str, Any]
) -> None:
    draft = data(_open(client, decide(client, declaration_id="D-1", version=2)["id"]))

    entry = db.execute(
        select(AuditEntry).where(
            AuditEntry.action == "inspection.opened", AuditEntry.entity_id == draft["id"]
        )
    ).scalar_one()

    assert {key: entry.details[key] for key in ("via", "revision", "revises", "report_sha256")} == {
        "via": "newer_controlled_version",
        "revision": 2,
        "revises": first["id"],
        "report_sha256": first["report_sha256"],
    }


def test_a_newer_version_without_a_control_outcome_is_not_inspected_again(
    client: TestClient, first: dict[str, Any]
) -> None:
    green = decide(
        client, declaration_id="D-1", version=2, line_items=[line(1, hs_code="01012100")]
    )

    refused = _open(client, green["id"])

    assert (refused.status_code, error(refused)["details"]) == (409, {"report_id": first["id"]})
    assert error(refused)["code"] == "report_exists"


def test_a_controlled_version_already_inspected_is_not_inspected_again(
    client: TestClient,
) -> None:
    in_force(client)
    decide(client, declaration_id="D-2")
    latest = decide(client, declaration_id="D-2", version=2)
    signed(client, ready(client, opened(client, latest["id"])))

    assert error(_open(client, latest["id"]))["code"] == "report_exists"


# --- back in the waiting list (ADR 0013: nothing to choose from) ----------------------------


def _waiting(client: TestClient) -> list[dict[str, Any]]:
    response = client.get("/v1/inspections", params={"status": "waiting"}, headers=OFFICER)
    assert response.status_code == 200, response.text
    found: list[dict[str, Any]] = data(response)
    return found


def _next(client: TestClient) -> Any:
    return client.post("/v1/inspections/next", headers=OTHER_OFFICER)


def test_a_newer_controlled_version_brings_the_declaration_back_to_the_waiting_list(
    client: TestClient, first: dict[str, Any]
) -> None:
    assert _waiting(client) == []
    controlled = decide(client, declaration_id="D-1", version=2)

    (item,) = _waiting(client)

    assert (item["declaration_id"], item["declaration_version"], item["decision_id"]) == (
        "D-1",
        2,
        controlled["id"],
    )
    assert item["waiting_since"] == controlled["decided_at"]
    assert item["inspection"] is None
    assert "reasons" not in item


def test_start_next_opens_it_as_the_next_revision(
    client: TestClient, first: dict[str, Any]
) -> None:
    controlled = decide(client, declaration_id="D-1", version=2)

    response = _next(client)

    draft = data(response)
    assert response.status_code == 201
    assert (draft["revision"], draft["decision_id"], draft["declaration_version"]) == (
        2,
        controlled["id"],
        2,
    )
    assert draft["opening"] == {
        "via": "newer_controlled_version",
        "reason": None,
        "note": None,
        "officer_initiated": False,
    }
    assert draft["revises"] == {
        "report_id": first["id"],
        "report_sha256": first["report_sha256"],
        "reason": None,
    }
    assert _waiting(client) == []
    assert error(_next(client))["code"] == "nothing_waiting"


def test_it_waits_since_its_first_controlled_version_after_the_report_oldest_first(
    client: TestClient, first: dict[str, Any]
) -> None:
    newer = decide(client, declaration_id="D-1", version=2)
    other = decide(client, declaration_id="D-9")
    decide(client, declaration_id="D-1", version=3)

    listed = _waiting(client)

    assert [(item["declaration_id"], item["waiting_since"]) for item in listed] == [
        ("D-1", newer["decided_at"]),
        ("D-9", other["decided_at"]),
    ]
    assert data(_next(client))["declaration_id"] == "D-1"


def test_a_report_on_its_latest_controlled_version_keeps_it_out_of_the_waiting_list(
    client: TestClient,
) -> None:
    in_force(client)
    decide(client, declaration_id="D-2")
    latest = decide(client, declaration_id="D-2", version=2)
    signed(client, ready(client, opened(client, latest["id"])))
    decide(client, declaration_id="D-2", version=3, line_items=[line(1, hs_code="01012100")])

    assert _waiting(client) == []
    assert error(_next(client))["code"] == "nothing_waiting"


def test_once_signed_the_newer_version_no_longer_waits(
    client: TestClient, first: dict[str, Any]
) -> None:
    decide(client, declaration_id="D-1", version=2)
    draft = data(_next(client))

    signed(client, ready(client, draft, OTHER_OFFICER), OTHER_OFFICER)

    assert _waiting(client) == []
