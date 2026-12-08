from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from portorium.audit.service import digest
from tests.factories import taxonomy_payload, text
from tests.support import (
    ADMIN,
    APPROVER,
    AUDITOR,
    AUTHOR,
    INTEGRATOR,
    OTHER_ADMIN,
    VERIFIER,
    bearer,
    data,
    enabled_plugin,
    error,
)

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "taxonomy" / "findings-v1.json"
ASSISTANT = {
    "id": "legal-assistant",
    "kind": "assistant",
    "signals": [],
    "base_url": "http://legal.test",
}


def _draft(client: TestClient, payload: dict[str, Any] | None = None) -> int:
    response = client.post("/v1/taxonomies", json=payload or taxonomy_payload(), headers=ADMIN)
    assert response.status_code == 201, response.text
    version: int = data(response)["version"]
    return version


def _active(client: TestClient) -> int:
    version = _draft(client)
    response = client.post(f"/v1/taxonomies/{version}/approve", headers=OTHER_ADMIN)
    assert response.status_code == 200, response.text
    return version


def _audit(client: TestClient, version: int) -> list[dict[str, Any]]:
    response = client.get(
        "/v1/audit", params={"entity_type": "taxonomy", "entity_id": str(version)}, headers=ADMIN
    )
    entries: list[dict[str, Any]] = data(response)
    return entries


# --- lifecycle -----------------------------------------------------------------------


def test_creating_a_taxonomy_stores_a_draft(client: TestClient) -> None:
    response = client.post("/v1/taxonomies", json=taxonomy_payload(), headers=ADMIN)

    assert response.status_code == 201
    taxonomy = data(response)
    assert (taxonomy["version"], taxonomy["status"], taxonomy["created_by"]) == (
        1,
        "draft",
        "admin-cy",
    )
    assert (taxonomy["reviewed_by"], taxonomy["reviewed_at"]) == (None, None)
    assert taxonomy["document"]["languages"] == ["en", "fr"]
    assert [t["code"] for t in taxonomy["document"]["types"]] == ["VAL.001", "VAL.002", "QTY.003"]


def test_invalid_taxonomy_document_is_refused_with_where_it_is_wrong(client: TestClient) -> None:
    untranslated = taxonomy_payload()
    untranslated["categories"][0]["label"] = {"en": "Valuation"}
    responses = [
        client.post("/v1/taxonomies", json=untranslated, headers=ADMIN),
        client.post("/v1/taxonomies", json=taxonomy_payload(languages=[]), headers=ADMIN),
        client.post("/v1/taxonomies", json=taxonomy_payload(extra=1), headers=ADMIN),
    ]

    assert [response.status_code for response in responses] == [422] * 3
    problem = error(responses[0])
    assert problem["code"] == "invalid_request"
    assert "category VAL label has no 'fr' text" in problem["details"][0]["message"]
    assert error(responses[1])["details"][0]["path"] == "body.languages"
    assert data(client.get("/v1/taxonomies", headers=ADMIN)) == []


def test_approval_by_someone_else_activates_and_supersedes_the_previous_taxonomy(
    client: TestClient,
) -> None:
    first = _active(client)
    second = _draft(client)

    response = client.post(
        f"/v1/taxonomies/{second}/approve", json={"comment": "agreed"}, headers=OTHER_ADMIN
    )

    assert response.status_code == 200
    approved = data(response)
    assert (approved["status"], approved["reviewed_by"]) == ("active", "admin-di")
    assert approved["review_comment"] == "agreed"
    assert approved["reviewed_at"] is not None
    previous = data(client.get(f"/v1/taxonomies/{first}", headers=VERIFIER))
    assert previous["status"] == "superseded"
    assert data(client.get("/v1/taxonomies/active", headers=VERIFIER))["version"] == second


def test_each_version_carries_the_fingerprint_of_its_document(client: TestClient) -> None:
    created = data(client.post("/v1/taxonomies", json=taxonomy_payload(), headers=ADMIN))
    version = created["version"]
    approved = data(client.post(f"/v1/taxonomies/{version}/approve", headers=OTHER_ADMIN))

    read = data(client.get(f"/v1/taxonomies/{version}", headers=VERIFIER))
    active = data(client.get("/v1/taxonomies/active", headers=VERIFIER))
    (listed,) = data(client.get("/v1/taxonomies", headers=VERIFIER))

    expected = digest(read["document"])
    for answer in (created, approved, read, active, listed):
        assert answer["document_sha256"] == expected


def test_author_cannot_approve_their_own_taxonomy(client: TestClient) -> None:
    version = _draft(client)

    response = client.post(f"/v1/taxonomies/{version}/approve", headers=ADMIN)

    assert response.status_code == 403
    assert error(response)["code"] == "separation_of_duties"
    assert data(client.get(f"/v1/taxonomies/{version}", headers=ADMIN))["status"] == "draft"


def test_rejection_needs_a_comment_and_is_final(client: TestClient) -> None:
    version = _draft(client)
    path = f"/v1/taxonomies/{version}"

    without = client.post(f"{path}/reject", json={}, headers=OTHER_ADMIN)
    response = client.post(
        f"{path}/reject", json={"comment": "labels unclear"}, headers=OTHER_ADMIN
    )
    approval = client.post(f"{path}/approve", headers=OTHER_ADMIN)
    again = client.post(f"{path}/reject", json={"comment": "again"}, headers=OTHER_ADMIN)

    assert without.status_code == 422
    assert (response.status_code, data(response)["status"]) == (200, "rejected")
    assert (data(response)["review_comment"], data(response)["reviewed_by"]) == (
        "labels unclear",
        "admin-di",
    )
    assert (approval.status_code, error(approval)["code"]) == (409, "conflict")
    assert again.status_code == 409


def test_active_taxonomy_cannot_be_approved_again(client: TestClient) -> None:
    version = _active(client)

    response = client.post(f"/v1/taxonomies/{version}/approve", headers=OTHER_ADMIN)

    assert response.status_code == 409
    assert (
        error(response)["message"] == "Only a draft taxonomy can be approved; this one is active."
    )


def test_reading_taxonomies(client: TestClient) -> None:
    none_active = client.get("/v1/taxonomies/active", headers=VERIFIER)
    first = _active(client)
    second = _draft(client)

    listing = client.get("/v1/taxonomies", headers=VERIFIER)
    page = client.get("/v1/taxonomies", params={"limit": 1, "offset": 1}, headers=VERIFIER)
    missing = client.get("/v1/taxonomies/99", headers=VERIFIER)

    assert (none_active.status_code, error(none_active)["code"]) == (404, "not_found")
    assert [t["version"] for t in data(listing)] == [second, first]
    assert listing.json()["meta"] == {"total": 2, "limit": 50, "offset": 0}
    assert [t["version"] for t in data(page)] == [first]
    assert page.json()["meta"] == {"total": 2, "limit": 1, "offset": 1}
    assert missing.status_code == 404
    assert client.post("/v1/taxonomies/99/approve", headers=OTHER_ADMIN).status_code == 404
    assert (
        client.post("/v1/taxonomies/99/reject", json={"comment": "x"}, headers=OTHER_ADMIN)
    ).status_code == 404


def test_listing_gives_a_summary_of_each_version_and_not_its_document(
    client: TestClient,
) -> None:
    version = _active(client)
    document = data(client.get(f"/v1/taxonomies/{version}", headers=VERIFIER))["document"]

    (summary,) = data(client.get("/v1/taxonomies", headers=VERIFIER))

    assert summary == {
        "version": version,
        "status": "active",
        "created_by": "admin-cy",
        "created_at": summary["created_at"],
        "reviewed_by": "admin-di",
        "reviewed_at": summary["reviewed_at"],
        "review_comment": None,
        "document_sha256": digest(document),
        "category_count": 2,
        "type_count": 3,
    }
    assert summary["created_at"] is not None
    assert summary["reviewed_at"] is not None
    assert summary["document_sha256"] == _audit(client, version)[0]["details"]["document_sha256"]


def test_document_is_returned_as_it_was_validated(client: TestClient) -> None:
    payload = taxonomy_payload()
    payload["types"][0]["label"] = text("  Undervaluation  ", "Sous-évaluation")

    stored = data(client.post("/v1/taxonomies", json=payload, headers=ADMIN))["document"]

    assert stored["types"][0]["label"] == {"en": "Undervaluation", "fr": "Sous-évaluation"}
    assert stored["types"][2]["wco_ref"] is None
    assert stored["types"][0]["fields"][0]["options"] == []


def test_example_taxonomy_can_be_loaded_and_approved(client: TestClient) -> None:
    example = json.loads(EXAMPLE.read_text(encoding="utf-8"))

    version = _draft(client, example)
    approved = client.post(f"/v1/taxonomies/{version}/approve", headers=OTHER_ADMIN)

    assert approved.status_code == 200
    active = data(client.get("/v1/taxonomies/active", headers=AUDITOR))
    assert len(active["document"]["types"]) == 69
    assert active["document"]["languages"] == ["en", "fr"]


# --- permissions ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "headers",
    [VERIFIER, AUTHOR, APPROVER, ADMIN, AUDITOR],
    ids=["verifier", "rule_author", "rule_approver", "risk_admin", "auditor"],
)
def test_officers_analysts_and_auditors_can_read_taxonomies(
    client: TestClient, headers: dict[str, str]
) -> None:
    version = _active(client)

    responses = [
        client.get("/v1/taxonomies", headers=headers),
        client.get("/v1/taxonomies/active", headers=headers),
        client.get(f"/v1/taxonomies/{version}", headers=headers),
    ]

    assert [response.status_code for response in responses] == [200, 200, 200]


def test_integrator_cannot_read_or_write_taxonomies(client: TestClient) -> None:
    version = _active(client)

    responses = [
        client.get("/v1/taxonomies", headers=INTEGRATOR),
        client.get("/v1/taxonomies/active", headers=INTEGRATOR),
        client.get(f"/v1/taxonomies/{version}", headers=INTEGRATOR),
        client.post("/v1/taxonomies", json=taxonomy_payload(), headers=INTEGRATOR),
    ]

    assert [response.status_code for response in responses] == [403] * 4
    assert {error(response)["code"] for response in responses} == {"forbidden"}


@pytest.mark.parametrize(
    "headers",
    [VERIFIER, AUTHOR, APPROVER, AUDITOR],
    ids=["verifier", "rule_author", "rule_approver", "auditor"],
)
def test_only_a_risk_admin_can_write_approve_or_reject_a_taxonomy(
    client: TestClient, headers: dict[str, str]
) -> None:
    version = _draft(client)

    responses = [
        client.post("/v1/taxonomies", json=taxonomy_payload(), headers=headers),
        client.post(f"/v1/taxonomies/{version}/approve", headers=headers),
        client.post(f"/v1/taxonomies/{version}/reject", json={"comment": "x"}, headers=headers),
    ]

    assert [response.status_code for response in responses] == [403] * 3
    assert data(client.get(f"/v1/taxonomies/{version}", headers=ADMIN))["status"] == "draft"


def test_assistant_acting_for_an_officer_can_read_the_active_taxonomy(
    client: TestClient,
) -> None:
    version = _active(client)
    enabled_plugin(client, **ASSISTANT)
    issued = client.post("/v1/plugins/legal-assistant/token", headers=VERIFIER)
    delegated = {"Authorization": f"Bearer {data(issued)['token']}"}

    read = client.get("/v1/taxonomies/active", headers=delegated)
    write = client.post("/v1/taxonomies", json=taxonomy_payload(), headers=delegated)

    assert (read.status_code, data(read)["version"]) == (200, version)
    assert write.status_code == 403


def test_holding_both_admin_roles_does_not_get_around_separation_of_duties(
    client: TestClient,
) -> None:
    both = bearer("admin-cy", "risk_admin", "auditor")
    version = _draft(client)

    response = client.post(f"/v1/taxonomies/{version}/approve", headers=both)

    assert error(response)["code"] == "separation_of_duties"


# --- audit ---------------------------------------------------------------------------


def test_creation_and_approval_are_audited_with_the_document_hash(client: TestClient) -> None:
    first = _active(client)
    second = _draft(client)
    client.post(f"/v1/taxonomies/{second}/approve", json={"comment": "ok"}, headers=OTHER_ADMIN)
    document = data(client.get(f"/v1/taxonomies/{second}", headers=ADMIN))["document"]

    entries = _audit(client, second)

    assert [(e["action"], e["actor"], e["entity_type"]) for e in entries] == [
        ("taxonomy.created", "admin-cy", "taxonomy"),
        ("taxonomy.approved", "admin-di", "taxonomy"),
    ]
    assert entries[0]["details"] == {"document_sha256": digest(document)}
    assert entries[1]["details"] == {
        "supersedes": first,
        "comment": "ok",
        "document_sha256": digest(document),
    }


def test_rejection_is_audited_with_the_comment_and_the_document_hash(
    client: TestClient,
) -> None:
    version = _draft(client)
    client.post(f"/v1/taxonomies/{version}/reject", json={"comment": "no"}, headers=OTHER_ADMIN)
    document = data(client.get(f"/v1/taxonomies/{version}", headers=ADMIN))["document"]

    (_, rejected) = _audit(client, version)

    assert (rejected["action"], rejected["actor"]) == ("taxonomy.rejected", "admin-di")
    assert rejected["details"] == {"comment": "no", "document_sha256": digest(document)}
    assert data(client.get("/v1/audit/verify", headers=ADMIN))["valid"] is True


def test_refused_approval_writes_nothing_to_the_audit_log(client: TestClient) -> None:
    version = _draft(client)

    client.post(f"/v1/taxonomies/{version}/approve", headers=ADMIN)

    assert [entry["action"] for entry in _audit(client, version)] == ["taxonomy.created"]
