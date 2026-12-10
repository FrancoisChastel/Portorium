from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from portorium.audit.service import digest
from tests.factories import settings_payload, text
from tests.support import (
    ADMIN,
    AUDITOR,
    OTHER_ADMIN,
    VERIFIER,
    active_policy,
    data,
    error,
)

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "settings" / "settings-v1.json"


def _draft(client: TestClient, payload: dict[str, Any] | None = None) -> int:
    response = client.post("/v1/settings", json=payload or settings_payload(), headers=ADMIN)
    assert response.status_code == 201, response.text
    version: int = data(response)["version"]
    return version


def _active(client: TestClient, payload: dict[str, Any] | None = None) -> int:
    version = _draft(client, payload)
    response = client.post(f"/v1/settings/{version}/approve", headers=OTHER_ADMIN)
    assert response.status_code == 200, response.text
    return version


def _audit(client: TestClient, version: int) -> list[dict[str, Any]]:
    response = client.get(
        "/v1/audit", params={"entity_type": "settings", "entity_id": str(version)}, headers=ADMIN
    )
    entries: list[dict[str, Any]] = data(response)
    return entries


# --- lifecycle -----------------------------------------------------------------------


def test_creating_settings_stores_a_draft_with_its_hash(client: TestClient) -> None:
    response = client.post("/v1/settings", json=settings_payload(), headers=ADMIN)

    assert response.status_code == 201
    created = data(response)
    assert (created["version"], created["status"], created["created_by"]) == (
        1,
        "draft",
        "admin-cy",
    )
    assert (created["reviewed_by"], created["reviewed_at"], created["review_comment"]) == (
        None,
        None,
        None,
    )
    assert created["document"]["report_language"] == "en"
    assert created["document_sha256"] == digest(created["document"])


def test_invalid_settings_are_refused_with_where_they_are_wrong(client: TestClient) -> None:
    untranslated = settings_payload(report_language="fr")
    untranslated["labels"]["channels"]["red"]["name"] = {"en": "Red"}
    responses = [
        client.post("/v1/settings", json=untranslated, headers=ADMIN),
        client.post("/v1/settings", json=settings_payload(report_language="pt"), headers=ADMIN),
        client.post("/v1/settings", json=settings_payload(extra=1), headers=ADMIN),
    ]

    assert [response.status_code for response in responses] == [422] * 3
    problem = error(responses[0])
    assert problem["code"] == "invalid_request"
    assert (
        "channel red name has no text in the report language 'fr'"
        in problem["details"][0]["message"]
    )
    assert "the report language 'pt' is not enabled" in error(responses[1])["details"][0]["message"]
    assert data(client.get("/v1/settings", headers=ADMIN)) == []


def test_approval_by_someone_else_activates_and_supersedes_the_previous_settings(
    client: TestClient,
) -> None:
    first = _active(client)
    second = _draft(client)

    response = client.post(
        f"/v1/settings/{second}/approve", json={"comment": "agreed"}, headers=OTHER_ADMIN
    )

    assert response.status_code == 200
    approved = data(response)
    assert (approved["status"], approved["reviewed_by"]) == ("active", "admin-di")
    assert approved["review_comment"] == "agreed"
    assert approved["reviewed_at"] is not None
    assert data(client.get(f"/v1/settings/{first}", headers=VERIFIER))["status"] == "superseded"
    assert data(client.get("/v1/settings/active", headers=VERIFIER))["version"] == second


def test_author_cannot_approve_their_own_settings(client: TestClient) -> None:
    version = _draft(client)

    response = client.post(f"/v1/settings/{version}/approve", headers=ADMIN)

    assert response.status_code == 403
    assert error(response) == {
        "code": "separation_of_duties",
        "message": "Settings cannot be approved by the person who wrote them.",
        "details": None,
    }
    assert data(client.get(f"/v1/settings/{version}", headers=ADMIN))["status"] == "draft"


def test_author_may_reject_their_own_draft(client: TestClient) -> None:
    version = _draft(client)

    response = client.post(
        f"/v1/settings/{version}/reject", json={"comment": "typo"}, headers=ADMIN
    )

    assert (response.status_code, data(response)["status"]) == (200, "rejected")


def test_rejection_needs_a_comment_and_is_final(client: TestClient) -> None:
    version = _draft(client)
    path = f"/v1/settings/{version}"

    without = client.post(f"{path}/reject", json={}, headers=OTHER_ADMIN)
    response = client.post(
        f"{path}/reject", json={"comment": "checklist unclear"}, headers=OTHER_ADMIN
    )
    approval = client.post(f"{path}/approve", headers=OTHER_ADMIN)
    again = client.post(f"{path}/reject", json={"comment": "again"}, headers=OTHER_ADMIN)

    assert without.status_code == 422
    assert (response.status_code, data(response)["status"]) == (200, "rejected")
    assert (data(response)["review_comment"], data(response)["reviewed_by"]) == (
        "checklist unclear",
        "admin-di",
    )
    assert (approval.status_code, error(approval)["code"]) == (409, "conflict")
    assert again.status_code == 409


def test_active_settings_cannot_be_approved_again(client: TestClient) -> None:
    version = _active(client)

    response = client.post(f"/v1/settings/{version}/approve", headers=OTHER_ADMIN)

    assert response.status_code == 409
    assert error(response)["message"] == (
        "Only draft settings can be approved; this version is active."
    )


def test_reading_settings(client: TestClient) -> None:
    none_active = client.get("/v1/settings/active", headers=VERIFIER)
    first = _active(client)
    second = _draft(client)

    listing = client.get("/v1/settings", headers=VERIFIER)
    page = client.get("/v1/settings", params={"limit": 1, "offset": 1}, headers=VERIFIER)
    missing = client.get("/v1/settings/99", headers=VERIFIER)

    assert (none_active.status_code, error(none_active)["code"]) == (404, "not_found")
    assert error(none_active)["message"] == "No settings are active."
    assert [summary["version"] for summary in data(listing)] == [second, first]
    assert listing.json()["meta"] == {"total": 2, "limit": 50, "offset": 0}
    assert [summary["version"] for summary in data(page)] == [first]
    assert page.json()["meta"] == {"total": 2, "limit": 1, "offset": 1}
    assert (missing.status_code, error(missing)["message"]) == (
        404,
        "Settings version 99 does not exist.",
    )
    assert client.post("/v1/settings/99/approve", headers=OTHER_ADMIN).status_code == 404
    assert (
        client.post("/v1/settings/99/reject", json={"comment": "x"}, headers=OTHER_ADMIN)
    ).status_code == 404


def test_listing_gives_a_summary_of_each_version_and_not_its_document(
    client: TestClient,
) -> None:
    version = _active(
        client,
        settings_payload(
            languages={"enabled": ["fr", "en"], "default": "fr"}, report_language="en"
        ),
    )
    document = data(client.get(f"/v1/settings/{version}", headers=VERIFIER))["document"]

    (summary,) = data(client.get("/v1/settings", headers=VERIFIER))

    assert summary == {
        "version": version,
        "status": "active",
        "created_by": "admin-cy",
        "created_at": summary["created_at"],
        "reviewed_by": "admin-di",
        "reviewed_at": summary["reviewed_at"],
        "review_comment": None,
        "document_sha256": digest(document),
        "enabled_languages": ["fr", "en"],
        "default_language": "fr",
        "report_language": "en",
    }
    assert summary["created_at"] is not None
    assert summary["reviewed_at"] is not None
    assert summary["document_sha256"] == _audit(client, version)[0]["details"]["document_sha256"]


def test_document_is_returned_as_it_was_validated(client: TestClient) -> None:
    payload = settings_payload()
    payload["labels"]["control_types"]["scanner"]["name"] = text("  Scanner  ", "Scanner")

    stored = data(client.post("/v1/settings", json=payload, headers=ADMIN))["document"]

    assert stored["labels"]["control_types"]["scanner"]["name"] == {
        "en": "Scanner",
        "fr": "Scanner",
    }
    assert stored["control_types"]["documentary"]["physical_scopes"] == []
    assert stored["control_types"]["none"] == {
        "sections": [],
        "physical_scopes": [],
        "checklist": [],
    }


def test_example_settings_can_be_loaded_and_approved(client: TestClient) -> None:
    example = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    active_policy(client)

    version = _draft(client, example)
    approved = client.post(f"/v1/settings/{version}/approve", headers=OTHER_ADMIN)

    assert approved.status_code == 200
    active = data(client.get("/v1/settings/active", headers=AUDITOR))
    assert active["document"]["languages"] == {"enabled": ["en", "fr"], "default": "en"}
    assert len(active["document"]["control_types"]["physical"]["checklist"]) == 8
    assert active["warnings"] == []


# --- audit ---------------------------------------------------------------------------


def test_creation_and_approval_are_audited_with_the_document_hash(client: TestClient) -> None:
    first = _active(client)
    second = _draft(client)
    client.post(f"/v1/settings/{second}/approve", json={"comment": "ok"}, headers=OTHER_ADMIN)
    document = data(client.get(f"/v1/settings/{second}", headers=ADMIN))["document"]

    entries = _audit(client, second)

    assert [(e["action"], e["actor"], e["entity_type"]) for e in entries] == [
        ("settings.created", "admin-cy", "settings"),
        ("settings.approved", "admin-di", "settings"),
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
    client.post(f"/v1/settings/{version}/reject", json={"comment": "no"}, headers=OTHER_ADMIN)
    document = data(client.get(f"/v1/settings/{version}", headers=ADMIN))["document"]

    (_, rejected) = _audit(client, version)

    assert (rejected["action"], rejected["actor"]) == ("settings.rejected", "admin-di")
    assert rejected["details"] == {"comment": "no", "document_sha256": digest(document)}
    assert data(client.get("/v1/audit/verify", headers=ADMIN))["valid"] is True


def test_refused_approval_writes_nothing_to_the_audit_log(client: TestClient) -> None:
    version = _draft(client)

    client.post(f"/v1/settings/{version}/approve", headers=ADMIN)

    assert [entry["action"] for entry in _audit(client, version)] == ["settings.created"]
