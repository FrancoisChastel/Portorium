"""Finding declarations by the start of their identifier."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.inspections_support import (
    ANYWHERE,
    ELSEWHERE,
    OFFICER,
    decide,
    in_force,
    opened,
    uncontrolled,
)
from tests.support import AUDITOR, INTEGRATOR, error

ITEM = {
    "declaration_id",
    "latest_version",
    "decided_at",
    "office",
    "channel",
    "control_type",
    "channel_rank",
    "inspection_status",
}


@pytest.fixture
def declarations(client: TestClient) -> dict[str, dict[str, Any]]:
    """Five declarations: three at NBO (one green, one with two versions), one at MSA and one
    whose identifier holds what a pattern would read as wildcards."""
    in_force(client)
    first = decide(client, declaration_id="D-2026-0001")
    decide(client, declaration_id="D-2026-0002")
    return {
        "first": first,
        "amended": decide(client, declaration_id="D-2026-0002", version=2),
        "green": uncontrolled(client, "D-2026-0003"),
        "msa": decide(client, declaration_id="D-2026-0004", office="MSA"),
        "wild": decide(client, declaration_id="X_1"),
    }


def _search(client: TestClient, headers: dict[str, str], **params: Any) -> Any:
    response = client.get("/v1/declarations", params=params, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _ids(client: TestClient, headers: dict[str, str], **params: Any) -> list[str]:
    return [item["declaration_id"] for item in _search(client, headers, **params)["data"]]


def test_declarations_are_found_by_the_start_of_their_identifier_in_any_case(
    client: TestClient, declarations: dict[str, dict[str, Any]]
) -> None:
    assert _ids(client, ANYWHERE, q="D-2026-000") == [
        "D-2026-0001",
        "D-2026-0002",
        "D-2026-0003",
        "D-2026-0004",
    ]
    assert _ids(client, ANYWHERE, q="d-2026-0002") == ["D-2026-0002"]
    assert _ids(client, ANYWHERE, q="2026") == []


def test_each_declaration_is_listed_once_with_its_latest_version_and_no_reason(
    client: TestClient, declarations: dict[str, dict[str, Any]]
) -> None:
    (amended,) = _search(client, OFFICER, q="D-2026-0002")["data"]

    assert set(amended) == ITEM
    assert amended["latest_version"] == 2
    assert amended["decided_at"] == declarations["amended"]["decided_at"]
    assert (amended["office"], amended["channel"], amended["control_type"]) == (
        "NBO",
        "orange",
        "documentary",
    )
    assert amended["channel_rank"] == {"rank": 1, "highest": 2}
    assert amended["inspection_status"] == "waiting"


def test_a_pattern_character_in_the_search_matches_only_itself(
    client: TestClient, declarations: dict[str, dict[str, Any]]
) -> None:
    assert _ids(client, ANYWHERE, q="X_") == ["X_1"]
    assert _ids(client, ANYWHERE, q="D_") == []


def test_each_result_says_where_its_inspection_stands(
    client: TestClient, declarations: dict[str, dict[str, Any]]
) -> None:
    opened(client, declarations["first"]["id"])

    found = {
        item["declaration_id"]: item["inspection_status"]
        for item in _search(client, OFFICER, q="D-2026")["data"]
    }

    assert found == {"D-2026-0001": "open", "D-2026-0002": "waiting", "D-2026-0003": "none"}


def test_an_officer_of_an_office_finds_only_that_offices_declarations(
    client: TestClient, declarations: dict[str, dict[str, Any]]
) -> None:
    other = client.get("/v1/declarations", params={"q": "D", "office": "MSA"}, headers=OFFICER)

    assert _ids(client, OFFICER, q="D") == ["D-2026-0001", "D-2026-0002", "D-2026-0003"]
    assert _ids(client, ELSEWHERE, q="D") == ["D-2026-0004"]
    assert (other.status_code, error(other)["code"]) == (403, "outside_office")


def test_analysts_filter_by_office_and_by_importer(
    client: TestClient, declarations: dict[str, dict[str, Any]]
) -> None:
    decide(client, declaration_id="D-2026-0005", importer={"id": "IMP-9", "name": "Other Ltd"})

    assert _ids(client, AUDITOR, q="D", office="MSA") == ["D-2026-0004"]
    assert _ids(client, AUDITOR, q="D", importer="IMP-9") == ["D-2026-0005"]
    assert _ids(client, ANYWHERE, q="D", office="MSA") == ["D-2026-0004"]


@pytest.mark.parametrize("headers", [ANYWHERE, INTEGRATOR], ids=["officer", "connector"])
def test_only_a_caller_with_the_full_view_may_list_an_importers_declarations(
    client: TestClient, declarations: dict[str, dict[str, Any]], headers: dict[str, str]
) -> None:
    """An officer chooses what to inspect with "start next", not by trader."""
    response = client.get(
        "/v1/declarations", params={"q": "D", "importer": "IMP-1"}, headers=headers
    )

    assert (response.status_code, error(response)["code"]) == (403, "forbidden")


def test_results_come_in_pages(client: TestClient, declarations: dict[str, dict[str, Any]]) -> None:
    first = _search(client, ANYWHERE, q="D", limit=2)
    second = _search(client, ANYWHERE, q="D", limit=2, offset=2)

    assert [item["declaration_id"] for item in first["data"]] == ["D-2026-0001", "D-2026-0002"]
    assert [item["declaration_id"] for item in second["data"]] == ["D-2026-0003", "D-2026-0004"]
    assert first["meta"] == {"total": 4, "limit": 2, "offset": 0}


def test_a_connector_is_not_told_where_inspections_stand(
    client: TestClient, declarations: dict[str, dict[str, Any]]
) -> None:
    found = _search(client, INTEGRATOR, q="D-2026-0001")["data"]

    assert [item["inspection_status"] for item in found] == [None]


@pytest.mark.parametrize("q", ["", "D 1", "D%", "x" * 65])
def test_a_search_that_names_no_identifier_is_refused(client: TestClient, q: str) -> None:
    response = client.get("/v1/declarations", params={"q": q}, headers=OFFICER)

    assert (response.status_code, error(response)["code"]) == (422, "invalid_request")


def test_a_search_needs_what_it_searches_for(client: TestClient) -> None:
    response = client.get("/v1/declarations", headers=OFFICER)

    assert (response.status_code, error(response)["code"]) == (422, "invalid_request")
