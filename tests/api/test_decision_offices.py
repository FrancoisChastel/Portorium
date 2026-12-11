"""Decisions are read where their declaration is.

A caller whose token names an office reads the decisions of the declarations at that office only:
those whose latest version was lodged there, as for declarations and inspections. Another
office's decision is not found, and the list of another office's declaration is empty, as for a
declaration that does not exist.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.inspections_support import ANYWHERE, ELSEWHERE, OFFICER, decide, in_force
from tests.support import bearer_at, data, error

AUDITOR_AT_MSA = bearer_at("MSA", "auditor-msa", "auditor")


@pytest.fixture
def at_msa(client: TestClient) -> dict[str, Any]:
    in_force(client)
    decision: dict[str, Any] = decide(client, declaration_id="M-1", office="MSA")
    return decision


def test_another_offices_decision_is_not_found(client: TestClient, at_msa: dict[str, Any]) -> None:
    path = f"/v1/decisions/{at_msa['id']}"

    other = client.get(path, headers=OFFICER)

    assert (other.status_code, error(other)["code"]) == (404, "not_found")
    assert data(client.get(path, headers=ELSEWHERE))["id"] == at_msa["id"]
    assert data(client.get(path, headers=ANYWHERE))["id"] == at_msa["id"]


def test_another_offices_declaration_has_no_decision_to_list(
    client: TestClient, at_msa: dict[str, Any]
) -> None:
    def listed(headers: dict[str, str]) -> list[str]:
        response = client.get("/v1/decisions", params={"declaration_id": "M-1"}, headers=headers)
        assert response.status_code == 200, response.text
        return [item["id"] for item in data(response)]

    assert listed(OFFICER) == []
    assert listed(ELSEWHERE) == [at_msa["id"]]


def test_another_offices_decision_has_no_reports_to_list_and_no_verification(
    client: TestClient, at_msa: dict[str, Any]
) -> None:
    nbo_auditor = bearer_at("NBO", "auditor-nbo", "auditor")

    reports = client.get(f"/v1/decisions/{at_msa['id']}/reports", headers=OFFICER)
    verified = client.post(f"/v1/decisions/{at_msa['id']}/verify", headers=nbo_auditor)
    own = client.post(f"/v1/decisions/{at_msa['id']}/verify", headers=AUDITOR_AT_MSA)

    assert (reports.status_code, error(reports)["code"]) == (404, "not_found")
    assert (verified.status_code, error(verified)["code"]) == (404, "not_found")
    assert own.status_code == 200, own.text


def test_the_decisions_of_a_declaration_that_moved_are_read_at_its_new_office(
    client: TestClient,
) -> None:
    in_force(client)
    first = decide(client, declaration_id="D-1")
    decide(client, declaration_id="D-1", version=2, office="MSA")

    old = client.get(f"/v1/decisions/{first['id']}", headers=OFFICER)
    new = client.get(f"/v1/decisions/{first['id']}", headers=ELSEWHERE)

    assert (old.status_code, error(old)["code"]) == (404, "not_found")
    assert new.status_code == 200, new.text
