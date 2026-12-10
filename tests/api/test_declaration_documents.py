"""Documents attached to a declaration: what the API accepts, stores and sends to plugins,
and how declarations decided before documents existed are treated."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from portorium.decisions.orm import Decision
from portorium.declarations.models import MAX_REFERENCE_LENGTH
from tests.conftest import FakePluginHosts, build_app
from tests.factories import declaration_payload, document, line
from tests.golden.snapshot import GOLDEN_DIR, load_tables, read_snapshot
from tests.support import (
    AUDITOR,
    INSPECTING_CONNECTOR,
    TEST_DATABASE_URL,
    active_policy,
    data,
    enabled_plugin,
    error,
    make_settings,
    tampering,
)

INVOICE = document()
PACKING_LIST = document(
    kind="packing_list",
    number="PL-77",
    date=None,
    issuer=None,
    reference="urn:uuid:6e8bc430-9c3a-11d9-9669-0800200c9a66",
    sha256="9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
)


def _decide(client: TestClient, **overrides: Any) -> Any:
    return client.post(
        "/v1/decisions", json=declaration_payload(**overrides), headers=INSPECTING_CONNECTOR
    )


def _decisions_stored(db: Session) -> int:
    return db.execute(select(func.count()).select_from(Decision)).scalar_one()


@contextmanager
def _client(**settings: Any) -> Iterator[TestClient]:
    with TestClient(build_app(make_settings(**settings))) as client:
        active_policy(client)
        yield client


# --- accepted and stored -------------------------------------------------------------


def test_documents_are_stored_with_the_declaration_snapshot(client: TestClient) -> None:
    active_policy(client)

    response = _decide(client, documents=[INVOICE, PACKING_LIST])

    assert response.status_code == 201, response.text
    assert data(response)["declaration"]["documents"] == [INVOICE | {"sha256": None}, PACKING_LIST]


def test_declaration_without_documents_is_stored_with_an_empty_list(client: TestClient) -> None:
    active_policy(client)

    decision = data(_decide(client))

    assert decision["declaration"]["documents"] == []


def test_decision_taken_on_documents_verifies_as_reproduced(client: TestClient) -> None:
    active_policy(client)
    decision = data(_decide(client, documents=[INVOICE, PACKING_LIST]))

    response = client.post(f"/v1/decisions/{decision['id']}/verify", headers=AUDITOR)

    assert data(response) == {"status": "reproduced", "differences": []}


def test_same_documents_written_differently_are_the_same_declaration(client: TestClient) -> None:
    active_policy(client)
    first = _decide(client, documents=[INVOICE])
    respelled = INVOICE | {
        "reference": "HTTPS://Files.Example/declarations/D-2026-000001/invoice.pdf",
        "sha256": None,
    }

    again = _decide(client, documents=[respelled])

    assert again.status_code == 200, again.text
    assert data(again)["id"] == data(first)["id"]


def test_changed_documents_under_the_same_version_are_a_conflict(client: TestClient) -> None:
    active_policy(client)
    _decide(client, documents=[INVOICE])

    response = _decide(client, documents=[INVOICE | {"number": "INV-2026-0043"}])

    assert response.status_code == 409
    assert error(response)["code"] == "declaration_conflict"


def test_reordered_documents_under_the_same_version_are_a_conflict(client: TestClient) -> None:
    active_policy(client)
    _decide(client, documents=[INVOICE, PACKING_LIST])

    response = _decide(client, documents=[PACKING_LIST, INVOICE])

    assert response.status_code == 409
    assert error(response)["code"] == "declaration_conflict"


def test_the_same_document_listed_twice_is_refused(client: TestClient) -> None:
    active_policy(client)

    response = _decide(client, documents=[INVOICE, PACKING_LIST, INVOICE])

    assert response.status_code == 422
    assert [item["path"] for item in error(response)["details"]] == ["body.documents"]


def test_reference_at_the_length_limit_is_resubmitted_and_verified(client: TestClient) -> None:
    active_policy(client)
    room = MAX_REFERENCE_LENGTH - len("https://files.example/")
    spaced = "https://files.example/" + "a b" * (room // 5) + "x" * (room % 5)
    first = _decide(client, documents=[INVOICE | {"reference": spaced}])

    again = _decide(client, documents=[INVOICE | {"reference": spaced}])
    verified = client.post(f"/v1/decisions/{data(first)['id']}/verify", headers=AUDITOR)

    stored = data(first)["declaration"]["documents"][0]["reference"]
    assert len(stored) == MAX_REFERENCE_LENGTH
    assert (first.status_code, again.status_code) == (201, 200)
    assert data(verified) == {"status": "reproduced", "differences": []}


def test_reference_that_grows_past_the_limit_once_encoded_is_refused(
    client: TestClient, db: Session
) -> None:
    active_policy(client)
    grows = "https://files.example/" + "a b" * 450

    response = _decide(client, documents=[INVOICE | {"reference": grows}])

    assert response.status_code == 422
    assert [item["path"] for item in error(response)["details"]] == ["body.documents.0.reference"]
    assert _decisions_stored(db) == 0


def test_signed_url_is_refused_and_its_signature_is_not_repeated(client: TestClient) -> None:
    active_policy(client)
    signed = "https://files.example/D-1/invoice.pdf?X-Amz-Signature=SIGNATURE123"

    response = _decide(client, documents=[INVOICE | {"reference": signed}])

    assert response.status_code == 422
    assert [item["path"] for item in error(response)["details"]] == ["body.documents.0.reference"]
    assert "SIGNATURE123" not in response.text


@pytest.mark.parametrize(
    ("overrides", "path"),
    [
        ({"importer": {"name": "Acme\x00Trading"}}, "body.importer.name"),
        (
            {"line_items": [line(description="Leather\x00footwear")]},
            "body.line_items.0.description",
        ),
        ({"line_items": [line(unit="pa\x00ir")]}, "body.line_items.0.unit"),
        ({"documents": [INVOICE | {"issuer": "Saigon\x00Shoes"}]}, "body.documents.0.issuer"),
        ({"documents": [INVOICE | {"number": "INV\x00-1"}]}, "body.documents.0.number"),
    ],
    ids=["party-name", "line-description", "line-unit", "issuer", "number"],
)
def test_nul_character_is_refused_rather_than_failing_the_database(
    client: TestClient, overrides: dict[str, Any], path: str
) -> None:
    active_policy(client)

    response = _decide(client, **overrides)

    assert response.status_code == 422, response.text
    assert [item["path"] for item in error(response)["details"]] == [path]


def test_stored_snapshot_that_no_longer_reads_back_is_reported_not_a_server_error(
    client: TestClient, db: Session, caplog: pytest.LogCaptureFixture
) -> None:
    active_policy(client)
    decision = data(_decide(client))
    row = db.get(Decision, decision["id"])
    assert row is not None
    unreadable = document(reference="https://files.example/" + "a%20" * 700)
    with tampering(db):
        row.declaration = row.declaration | {"documents": [unreadable]}
    caplog.set_level(logging.ERROR, logger="portorium.decisions.service")

    response = _decide(client)

    assert response.status_code == 409
    body = error(response)
    assert (body["code"], body["details"]) == (
        "stored_decision_unreadable",
        {"decision_id": decision["id"]},
    )
    (record,) = [r for r in caplog.records if r.getMessage() == "stored_decision_unreadable"]
    assert (record.levelno, getattr(record, "decision_id", None)) == (logging.ERROR, decision["id"])


# --- reference schemes ---------------------------------------------------------------


@pytest.mark.parametrize(
    "reference",
    [
        "http://files.example/D-1/invoice.pdf",
        "file:///srv/declarations/D-1/invoice.pdf",
        "ftp://files.example/D-1/invoice.pdf",
        "data:application/pdf;base64,JVBERi0xLjQK",
        "javascript:alert(1)",
        "java" + chr(9) + "script:alert(1)",
    ],
    ids=["http", "file", "ftp", "data", "javascript", "javascript-with-a-tab"],
)
def test_reference_with_a_scheme_the_deployment_does_not_accept_is_refused(
    client: TestClient, db: Session, reference: str
) -> None:
    active_policy(client)

    response = _decide(client, documents=[INVOICE, PACKING_LIST | {"reference": reference}])

    assert response.status_code == 422
    body = error(response)
    assert body["code"] == "invalid_request"
    assert [item["path"] for item in body["details"]] == ["body.documents.1.reference"]
    assert "https, urn" in body["details"][0]["message"]
    assert reference not in response.text
    assert _decisions_stored(db) == 0


def test_every_refused_reference_is_reported(client: TestClient) -> None:
    active_policy(client)
    documents = [
        INVOICE | {"reference": "http://files.example/1"},
        PACKING_LIST,
        INVOICE | {"reference": "ftp://files.example/3"},
    ]

    response = _decide(client, documents=documents)

    paths = [item["path"] for item in error(response)["details"]]
    assert paths == ["body.documents.0.reference", "body.documents.2.reference"]


def test_accepted_schemes_are_the_deployments_choice() -> None:
    with _client(document_reference_schemes="s3") as client:
        refused = _decide(client, documents=[INVOICE])
        accepted = _decide(
            client, documents=[INVOICE | {"reference": "s3://customs-files/D-1/invoice.pdf"}]
        )

    assert error(refused)["code"] == "invalid_request"
    assert accepted.status_code == 201, accepted.text


def test_resubmission_returns_the_stored_decision_after_the_schemes_are_narrowed(
    tmp_path: Path,
) -> None:
    database_url = TEST_DATABASE_URL or f"sqlite:///{tmp_path / 'narrowed.db'}"
    plain_http = INVOICE | {"reference": "http://files.example/D-1/invoice.pdf"}
    with _client(database_url=database_url, document_reference_schemes="http,https") as before:
        first = _decide(before, documents=[plain_http])
    narrowed = make_settings(database_url=database_url, document_reference_schemes="https")

    with TestClient(build_app(narrowed)) as after:
        same = _decide(after, documents=[plain_http])
        changed = _decide(after, documents=[plain_http | {"number": "INV-2"}])
        amended = _decide(after, version=2, documents=[plain_http])

    assert first.status_code == 201, first.text
    assert (same.status_code, data(same)["id"]) == (200, data(first)["id"])
    assert error(changed)["code"] == "declaration_conflict"
    assert error(amended)["code"] == "invalid_request"


def test_without_accepted_schemes_documents_are_listed_without_references() -> None:
    with _client(document_reference_schemes="") as client:
        refused = _decide(client, documents=[INVOICE])
        accepted = _decide(client, documents=[INVOICE | {"reference": None}])

    assert error(refused)["details"][0]["path"] == "body.documents.0.reference"
    assert accepted.status_code == 201, accepted.text


@pytest.mark.parametrize(
    "reference",
    [
        "https://clerk:hunter2@files.example/D-1/invoice.pdf",
        "s3://hunter2@customs-files/D-1/invoice.pdf",
    ],
    ids=["accepted-scheme", "other-scheme"],
)
def test_reference_with_credentials_is_refused_even_when_its_scheme_is_accepted(
    reference: str,
) -> None:
    with _client(document_reference_schemes="https,s3") as client:
        response = _decide(client, documents=[INVOICE | {"reference": reference}])

    assert response.status_code == 422
    assert [item["path"] for item in error(response)["details"]] == ["body.documents.0.reference"]
    assert "hunter2" not in response.text


# --- plugins -------------------------------------------------------------------------


def _signal_request_documents(
    client: TestClient, plugin_hosts: FakePluginHosts, **overrides: Any
) -> Any:
    answer = {"model_version": "xgb-7", "signals": [{"name": "p_fraud", "score": 0.1}]}
    plugin_hosts.handlers["ml-scorer.test"] = lambda request: httpx.Response(200, json=answer)
    _decide(client, **overrides)
    (request,) = plugin_hosts.requests
    return json.loads(request.content)["declaration"]["documents"]


def test_signal_request_carries_the_declarations_documents(
    client: TestClient, plugin_hosts: FakePluginHosts
) -> None:
    active_policy(client)
    enabled_plugin(client)

    sent = _signal_request_documents(client, plugin_hosts, documents=[INVOICE, PACKING_LIST])

    assert sent == [INVOICE | {"sha256": None}, PACKING_LIST]


def test_signal_request_carries_an_empty_list_when_there_are_no_documents(
    client: TestClient, plugin_hosts: FakePluginHosts
) -> None:
    active_policy(client)
    enabled_plugin(client)

    assert _signal_request_documents(client, plugin_hosts) == []


# --- declarations decided by 0.1 ------------------------------------------------------


V0_1 = GOLDEN_DIR / "v0.1.0.json"
"""What 0.1 stored: declarations from before documents existed."""


def _decided_by_0_1() -> list[Any]:
    rows = read_snapshot(V0_1)["tables"]["decisions"]
    return [
        pytest.param(row, id=f"{row['declaration_id']}v{row['declaration_version']}")
        for row in rows
    ]


@contextmanager
def _golden_client() -> Iterator[TestClient]:
    snapshot = read_snapshot(V0_1)
    settings = make_settings(
        sampling_seed=snapshot["sampling_seed"], sampling_seed_id=snapshot["sampling_seed_id"]
    )
    app = build_app(settings)
    load_tables(app.state.engine, snapshot["tables"])
    with TestClient(app) as client:
        yield client


def _resubmit(client: TestClient, declaration: dict[str, Any]) -> Any:
    return client.post("/v1/decisions", json=declaration, headers=INSPECTING_CONNECTOR)


@pytest.mark.parametrize("row", _decided_by_0_1())
def test_resubmitting_a_declaration_decided_by_0_1_is_not_a_conflict(row: dict[str, Any]) -> None:
    stored = row["declaration"]
    assert "documents" not in stored

    with _golden_client() as client:
        as_sent_then = _resubmit(client, stored)
        with_no_documents = _resubmit(client, stored | {"documents": []})

    for response in (as_sent_then, with_no_documents):
        assert response.status_code == 200, response.text
        assert data(response)["id"] == row["id"]
        assert data(response)["declaration"] == stored


def test_adding_documents_to_a_declaration_decided_by_0_1_needs_a_new_version() -> None:
    row = read_snapshot(V0_1)["tables"]["decisions"][0]

    with _golden_client() as client:
        response = _resubmit(client, row["declaration"] | {"documents": [INVOICE]})

    assert response.status_code == 409
    assert error(response)["code"] == "declaration_conflict"
