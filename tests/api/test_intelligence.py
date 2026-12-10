"""Intelligence signals recorded with reports are listed for analysts, as of a time."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from portorium.auth.dependencies import current_principal
from portorium.auth.principal import Principal
from portorium.db import utcnow
from portorium.reports.orm import InspectionReport
from tests.inspections_support import OFFICER, decide, in_force, opened
from tests.reports_support import delegated_by, ready, revise, signed, write
from tests.support import AUDITOR, bearer, bearer_at, data, error, tampering

SIGNAL = {"category": "smuggling_route", "note": "Same consignee as the seizure in May."}
ANALYST = bearer("analyst-kim", "rule_author")


def _report(
    client: TestClient, declaration_id: str, signal: dict[str, Any] | None
) -> dict[str, Any]:
    inspection = ready(client, opened(client, decide(client, declaration_id=declaration_id)["id"]))
    if signal is not None:
        inspection = write(client, inspection, {"kind": "details_updated", "intelligence": signal})
    return signed(client, inspection)


@pytest.fixture
def reports(client: TestClient) -> list[dict[str, Any]]:
    """Two reports with a signal and one without."""
    in_force(client)
    return [
        _report(client, "D-1", SIGNAL),
        _report(client, "D-2", None),
        _report(client, "D-3", SIGNAL | {"category": "document_fraud"}),
    ]


def _listed(client: TestClient, headers: dict[str, str] = ANALYST, **params: str) -> Any:
    return client.get("/v1/intelligence", params=params, headers=headers)


def test_the_list_holds_each_signal_with_its_declaration_office_and_signing_time(
    client: TestClient, reports: list[dict[str, Any]]
) -> None:
    response = _listed(client)

    assert data(response) == [
        {
            "report_id": reports[0]["id"],
            "declaration_id": "D-1",
            "declaration_version": 1,
            "office": "NBO",
            "signed_at": reports[0]["signed_at"],
            "category": "smuggling_route",
            "note": SIGNAL["note"],
        },
        {
            "report_id": reports[2]["id"],
            "declaration_id": "D-3",
            "declaration_version": 1,
            "office": "NBO",
            "signed_at": reports[2]["signed_at"],
            "category": "document_fraud",
            "note": SIGNAL["note"],
        },
    ]
    assert response.json()["meta"] == {"total": 2, "limit": 50, "offset": 0}


def test_as_of_gives_the_list_as_it_was_then(
    client: TestClient, reports: list[dict[str, Any]]
) -> None:
    before = (utcnow() - timedelta(days=1)).isoformat()

    assert data(_listed(client, as_of=before)) == []
    assert len(data(_listed(client, as_of=reports[0]["signed_at"]))) == 1


def test_a_revision_that_removes_a_signal_removes_it_from_the_list_from_then_on(
    client: TestClient, reports: list[dict[str, Any]]
) -> None:
    draft = data(revise(client, reports[0]))
    cleared = write(client, draft, {"kind": "details_updated", "intelligence": None})
    revised = signed(client, cleared)

    now = [item["declaration_id"] for item in data(_listed(client))]
    then = [item["report_id"] for item in data(_listed(client, as_of=reports[2]["signed_at"]))]

    assert now == ["D-3"]
    assert then == [reports[0]["id"], reports[2]["id"]]
    assert revised["revision"] == 2


def test_officers_never_see_the_list(client: TestClient, reports: list[dict[str, Any]]) -> None:
    refused = [_listed(client, OFFICER), _listed(client, delegated_by(client, OFFICER))]
    combined = _listed(client, bearer("officer-flo", "verifier", "auditor"))

    assert [(r.status_code, error(r)["code"]) for r in refused] == [(403, "forbidden")] * 2
    assert (combined.status_code, error(combined)["code"]) == (403, "role_conflict")
    assert data(_listed(client, AUDITOR)) != []


def test_the_list_still_refuses_an_officer_past_authentication(
    app: FastAPI, client: TestClient, reports: list[dict[str, Any]]
) -> None:
    """Defence in depth: should an officer who also reads rules get past authentication, the
    list would still be refused to them."""
    officer = Principal("officer-flo", frozenset({"verifier", "auditor"}))
    app.dependency_overrides[current_principal] = lambda: officer

    refused = client.get("/v1/intelligence")

    assert (refused.status_code, error(refused)["code"]) == (403, "forbidden")


def test_an_analyst_scoped_to_an_office_sees_only_that_office(
    client: TestClient, reports: list[dict[str, Any]]
) -> None:
    elsewhere = bearer_at("MSA", "analyst-lee", "auditor")

    assert data(_listed(client, elsewhere)) == []
    assert error(_listed(client, elsewhere, office="NBO"))["code"] == "outside_office"
    assert len(data(_listed(client, ANALYST, office="NBO"))) == 2


def test_as_of_must_name_its_time_zone(client: TestClient, reports: list[dict[str, Any]]) -> None:
    assert _listed(client, as_of="2026-12-08T10:00:00").status_code == 422


def test_a_report_whose_signal_cannot_be_read_is_named(
    client: TestClient, reports: list[dict[str, Any]], db: Session
) -> None:
    row = db.get(InspectionReport, reports[2]["id"])
    assert row is not None
    with tampering(db):
        details = row.frozen_inputs["draft"]["details"] | {"intelligence": None}
        draft = row.frozen_inputs["draft"] | {"details": details}
        row.frozen_inputs = row.frozen_inputs | {"draft": draft}

    response = _listed(client)

    assert response.status_code == 409
    assert error(response)["code"] == "report_unreadable"
    assert error(response)["details"] == {"report_id": reports[2]["id"]}
