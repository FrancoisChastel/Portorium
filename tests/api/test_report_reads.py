"""Reading reports: the report, its rendering in a language, the signature, and the lists."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.inspections_support import ELSEWHERE, OFFICER, decide, opened
from tests.reports_support import delegated_by, first_report, ready, signed
from tests.support import AUDITOR, data, error


@pytest.fixture
def report(client: TestClient) -> dict[str, Any]:
    return first_report(client)


def _get(client: TestClient, report: dict[str, Any], headers: dict[str, str], **params: str) -> Any:
    return client.get(f"/v1/reports/{report['id']}", params=params, headers=headers)


def test_a_report_is_read_in_its_official_language_unless_another_is_asked_for(
    client: TestClient, report: dict[str, Any]
) -> None:
    official = data(_get(client, report, AUDITOR))
    courtesy = data(_get(client, report, AUDITOR, lang="fr"))

    assert (official["official"], official["rendering"]["language"]) == (True, "en")
    assert (courtesy["official"], courtesy["rendering"]["language"]) == (False, "fr")
    assert courtesy["report"] == official["report"]
    assert courtesy["report_sha256"] == official["report_sha256"] == report["report_sha256"]
    assert courtesy["rendering"]["control_instructed"] == {
        "code": "documentary",
        "text": "Contr\u00f4le documentaire",
    }


def test_a_language_the_settings_do_not_enable_is_refused(
    client: TestClient, report: dict[str, Any]
) -> None:
    response = _get(client, report, AUDITOR, lang="de")

    assert response.status_code == 422
    assert error(response)["details"] == [
        {"path": "lang", "message": "'de' is not a language of these settings."}
    ]


def test_the_signature_data_says_how_to_check_the_report(
    client: TestClient, report: dict[str, Any]
) -> None:
    read = data(_get(client, report, AUDITOR))

    assert read["signature"]["algorithm"] == "RS256"
    assert read["signature"]["report_sha256"] == read["report_sha256"]
    assert read["signature"]["jws"].count(".") == 2
    assert read["frozen_inputs_sha256"] == read["report"]["frozen_inputs_sha256"]
    assert read["report_builder_version"] == read["report"]["report_builder_version"] == 2


def test_reports_are_listed_by_declaration_and_by_any_of_its_decisions(
    client: TestClient, report: dict[str, Any]
) -> None:
    amended = decide(client, version=2)

    by_declaration = client.get(
        "/v1/reports", params={"declaration_id": "D-2026-000001"}, headers=AUDITOR
    )
    by_decision = client.get(f"/v1/decisions/{amended['id']}/reports", headers=AUDITOR)
    none = client.get("/v1/reports", params={"declaration_id": "D-OTHER"}, headers=AUDITOR)
    missing = client.get("/v1/decisions/no-such-decision/reports", headers=AUDITOR)

    summary = {key: value for key, value in report.items() if key in data(by_decision)[0]}
    assert data(by_declaration) == data(by_decision) == [summary]
    assert data(none) == []
    assert (missing.status_code, error(missing)["code"]) == (404, "not_found")


def test_an_officer_scoped_to_another_office_does_not_reach_the_report(
    client: TestClient, report: dict[str, Any]
) -> None:
    listed = client.get(
        "/v1/reports", params={"declaration_id": "D-2026-000001"}, headers=ELSEWHERE
    )
    by_decision = client.get(
        f"/v1/decisions/{report['report']['header']['decision_id']}/reports", headers=ELSEWHERE
    )
    read = _get(client, report, ELSEWHERE)
    verified = client.post(f"/v1/reports/{report['id']}/verify", headers=ELSEWHERE)

    assert data(listed) == []
    assert (by_decision.status_code, error(by_decision)["code"]) == (404, "not_found")
    assert (read.status_code, verified.status_code) == (404, 404)


def test_a_delegated_token_reads_reports_without_the_officer_who_signed(
    client: TestClient, report: dict[str, Any]
) -> None:
    headers = delegated_by(client, OFFICER)

    read = _get(client, report, headers)
    listed = client.get("/v1/reports", params={"declaration_id": "D-2026-000001"}, headers=headers)

    assert data(read)["signed_by"] is None
    assert data(read)["report"]["header"]["officer"] is None
    assert [item["signed_by"] for item in data(listed)] == [None]
    assert "officer-" not in read.text + listed.text


def test_reports_of_two_declarations_are_kept_apart(
    client: TestClient, report: dict[str, Any]
) -> None:
    other = signed(
        client, ready(client, opened(client, decide(client, declaration_id="D-2")["id"]))
    )

    listed = client.get("/v1/reports", params={"declaration_id": "D-2"}, headers=AUDITOR)

    assert [item["id"] for item in data(listed)] == [other["id"]]
    assert (other["revision"], other["supersedes"]) == (1, None)
