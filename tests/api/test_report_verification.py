"""A signed report verifies from its frozen inputs: same report, same hash, valid signature, the
audit entry that binds them, and the inspection's chain ending at the report's head.

Each tampering case changes rows the way someone who owns the tables could, and must be named.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Callable
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from portorium.audit.orm import AuditEntry
from portorium.audit.service import recomputed_hash
from portorium.auth.keys import PlatformKeys
from portorium.auth.report_keys import load_report_keys
from portorium.canonical import canonical_json, digest
from portorium.configuration.orm import SettingsVersion
from portorium.inspections.orm import Inspection, InspectionEvent
from portorium.outcomes.taxonomy_orm import TaxonomyVersion
from portorium.reports.builder import build_report, report_digest
from portorium.reports.orm import InspectionReport
from portorium.reports.reads import documents_named
from portorium.reports.signature import SIGNATURE_TYPE, sign_report
from tests.inspections_support import OFFICER
from tests.reports_support import delegated_by, first_report, revise, signed, signed_report
from tests.support import AUDITOR, PUBLIC_URL, data, error, make_settings, tampering

Tamper = Callable[[Session, InspectionReport], None]


@pytest.fixture
def report(client: TestClient) -> dict[str, Any]:
    return first_report(client)


def _verify(client: TestClient, report: dict[str, Any], headers: dict[str, str] = AUDITOR) -> Any:
    response = client.post(f"/v1/reports/{report['id']}/verify", headers=headers)
    assert response.status_code == 200, response.text
    return data(response)


def _row(db: Session, report: dict[str, Any]) -> InspectionReport:
    db.expire_all()
    row = db.get(InspectionReport, report["id"])
    assert row is not None
    return row


def test_a_signed_report_is_reproduced(client: TestClient, report: dict[str, Any]) -> None:
    assert _verify(client, report) == {"status": "reproduced", "differences": []}
    assert _verify(client, report, OFFICER)["status"] == "reproduced"


def _answer_changed(frozen: dict[str, Any]) -> dict[str, Any]:
    checks = [check | {"answer": "not_confirmed"} for check in frozen["draft"]["reason_checks"]]
    return frozen | {"draft": frozen["draft"] | {"reason_checks": checks}}


def _frozen_inputs(db: Session, row: InspectionReport) -> None:
    row.frozen_inputs = _answer_changed(row.frozen_inputs)


def _frozen_inputs_rehashed(db: Session, row: InspectionReport) -> None:
    """The frozen inputs changed, and both hashes on the row made to match: only the audit entry
    and the signature still say what was signed."""
    changed = _answer_changed(row.frozen_inputs)
    documents = documents_named(db, changed)
    rebuilt = build_report(changed, documents.taxonomy, documents.settings)
    row.frozen_inputs = changed
    row.frozen_inputs_sha256 = digest(changed)
    row.report_sha256 = report_digest(rebuilt)


def _column(name: str, value: Any) -> Tamper:
    return lambda db, row: setattr(row, name, value)


def _signature_of_another_hash(db: Session, row: InspectionReport) -> None:
    keys = PlatformKeys.load(make_settings())
    row.signature = sign_report(keys, row.id, "0" * 64).jws


def _audit_entry(change: Callable[[AuditEntry], None]) -> Tamper:
    def tamper(db: Session, row: InspectionReport) -> None:
        entry = db.execute(
            select(AuditEntry).where(AuditEntry.action == "inspection.signed")
        ).scalar_one()
        change(entry)

    return tamper


def _rehashed_details(entry: AuditEntry) -> None:
    entry.details = entry.details | {"report_sha256": "0" * 64}
    entry.hash = recomputed_hash(entry)


def _event(db: Session, row: InspectionReport) -> None:
    event = db.get(InspectionEvent, (row.inspection_id, 2))
    assert event is not None
    event.payload = event.payload | {"answer": "not_checked"}


def _label(db: Session, row: InspectionReport) -> None:
    taxonomy = db.get(TaxonomyVersion, 1)
    assert taxonomy is not None
    categories = [
        c | {"label": {"en": "Value", "fr": "Valeur"}} for c in taxonomy.document["categories"]
    ]
    taxonomy.document = taxonomy.document | {"categories": categories}


def _reworded_with_its_audit_hash(db: Session, row: InspectionReport) -> None:
    """The reviewer's probe: the wording of a type changed, and the hash its audit entry
    records made to match, so only the hash frozen under the signature still says what it was."""
    taxonomy = db.get(TaxonomyVersion, 1)
    assert taxonomy is not None
    types = [
        kind
        | {
            "label": {"en": "No discrepancy", "fr": "Aucun"},
            "summary": {"en": "Nothing.", "fr": "Rien."},
        }
        for kind in taxonomy.document["types"]
    ]
    taxonomy.document = taxonomy.document | {"types": types}
    db.flush()
    db.refresh(taxonomy)
    entries = db.execute(select(AuditEntry).where(AuditEntry.entity_type == "taxonomy")).scalars()
    for entry in entries:
        entry.details = entry.details | {"document_sha256": digest(taxonomy.document)}
        entry.hash = recomputed_hash(entry)


def _settings_reworded(db: Session, row: InspectionReport) -> None:
    settings = db.get(SettingsVersion, 1)
    assert settings is not None
    labels = settings.document["labels"]
    documentary = {"name": {"en": "Nothing checked"}, "instruction": {"en": "Do nothing."}}
    control_types = labels["control_types"] | {"documentary": documentary}
    settings.document = settings.document | {"labels": labels | {"control_types": control_types}}


def _unreadable(db: Session, row: InspectionReport) -> None:
    row.frozen_inputs = {"versions": row.frozen_inputs["versions"]}


def _unknown_builder(db: Session, row: InspectionReport) -> None:
    versions = row.frozen_inputs["versions"] | {"report_builder": 99}
    row.frozen_inputs = row.frozen_inputs | {"versions": versions}


def _inspection_head(db: Session, row: InspectionReport) -> None:
    inspection = db.get(Inspection, row.inspection_id)
    assert inspection is not None
    inspection.last_hash = "f" * 64


def _signed_event_removed(db: Session, row: InspectionReport) -> None:
    event = db.get(InspectionEvent, (row.inspection_id, row.last_sequence))
    db.delete(event)


CASES: dict[str, tuple[Tamper, set[str]]] = {
    "unreadable-inputs": (_unreadable, {"report.frozen_inputs_sha256", "report.inputs"}),
    "unknown-builder": (
        _unknown_builder,
        {"report.frozen_inputs_sha256", "report.report_builder_version"},
    ),
    "inspection-head": (_inspection_head, {"report.inspection"}),
    "signed-event-removed": (_signed_event_removed, {"report.chain"}),
    "frozen-inputs": (_frozen_inputs, {"report.frozen_inputs_sha256", "report.report_sha256"}),
    "frozen-inputs-and-row-hashes": (
        _frozen_inputs_rehashed,
        {"report.audit.frozen_inputs_sha256", "report.audit.report_sha256", "report.signature"},
    ),
    "version-inspected": (_column("declaration_version", 2), {"report.declaration_version"}),
    "result": (_column("result", "irregularity"), {"report.result"}),
    "signer": (_column("signed_by", "mallory"), {"report.signed_by"}),
    "head": (
        _column("last_hash", "f" * 64),
        {"report.last_hash", "report.audit.last_hash", "report.audit.event_sha256"},
    ),
    "signature": (_signature_of_another_hash, {"report.signature"}),
    "key-id": (_column("key_id", "another-key"), {"report.key_id", "report.audit.key_id"}),
    "audit-details": (
        _audit_entry(lambda entry: setattr(entry, "details", entry.details | {"revision": 7})),
        {"report.audit_entry", "report.audit.revision"},
    ),
    "audit-details-rehashed": (
        _audit_entry(_rehashed_details),
        {"report.audit_entry", "report.audit.report_sha256"},
    ),
    "audit-entry-renamed": (
        _audit_entry(lambda entry: setattr(entry, "action", "inspection.noted")),
        {"report.audit_entry"},
    ),
    "event-chain": (_event, {"report.chain"}),
    "taxonomy": (_label, {"report.taxonomy"}),
    "taxonomy-and-its-audit-hash": (_reworded_with_its_audit_hash, {"report.taxonomy"}),
    "settings": (_settings_reworded, {"report.settings"}),
}


@pytest.mark.parametrize("case", sorted(CASES))
def test_tampering_is_a_mismatch_named_by_what_was_changed(
    client: TestClient, db: Session, report: dict[str, Any], case: str
) -> None:
    tamper, names = CASES[case]
    with tampering(db):
        tamper(db, _row(db, report))

    verified = _verify(client, report)

    assert verified["status"] == "mismatch"
    assert {difference["field"] for difference in verified["differences"]} == names


def test_a_report_whose_frozen_inputs_changed_is_not_shown(
    client: TestClient, db: Session, report: dict[str, Any]
) -> None:
    with tampering(db):
        _frozen_inputs(db, _row(db, report))

    response = client.get(f"/v1/reports/{report['id']}", headers=AUDITOR)

    assert response.status_code == 409
    assert error(response)["code"] == "report_unreadable"


def _rotated(app: FastAPI, *, retire: bool = False, lose: bool = False) -> PlatformKeys:
    """The platform key is replaced. The old one is listed as retired, declared lost, or
    forgotten."""
    old = app.state.context.keys
    new = PlatformKeys.load(make_settings(signing_key_pem=None))
    retired = {"keys": [old.jwks()["keys"][0] | {"retired_at": "2026-12-01T00:00:00+00:00"}]}
    settings = make_settings(
        report_retired_keys=json.dumps(retired) if retire else None,
        report_lost_key_ids=old.kid if lose else "",
    )
    app.state.context = dataclasses.replace(
        app.state.context, keys=new, report_keys=load_report_keys(settings, new)
    )
    return new


def _read(client: TestClient, report: dict[str, Any]) -> Any:
    return client.get(f"/v1/reports/{report['id']}", headers=AUDITOR)


def test_a_report_signed_with_a_retired_key_still_verifies_and_reads(
    app: FastAPI, client: TestClient, report: dict[str, Any]
) -> None:
    _rotated(app, retire=True)

    assert _verify(client, report) == {"status": "reproduced", "differences": []}
    assert data(_read(client, report))["signature"]["status"] == "valid"


def test_a_key_the_configuration_does_not_know_is_a_mismatch_and_the_report_is_not_shown(
    app: FastAPI, client: TestClient, report: dict[str, Any]
) -> None:
    _rotated(app)

    verified = _verify(client, report)

    assert verified == {
        "status": "mismatch",
        "differences": [{"field": "report.signature", "stored": "unknown_key", "recomputed": None}],
    }
    assert error(_read(client, report))["code"] == "report_unreadable"


def test_a_clean_report_whose_key_was_declared_lost_is_key_unavailable(
    app: FastAPI, client: TestClient, report: dict[str, Any]
) -> None:
    _rotated(app, lose=True)

    assert _verify(client, report) == {"status": "key_unavailable", "differences": []}
    assert data(_read(client, report))["signature"]["status"] == "key_unavailable"


def test_a_tampered_report_is_a_mismatch_even_when_its_key_was_declared_lost(
    app: FastAPI, client: TestClient, db: Session, report: dict[str, Any]
) -> None:
    _rotated(app, lose=True)
    with tampering(db):
        _column("result", "irregularity")(db, _row(db, report))

    verified = _verify(client, report)

    assert verified["status"] == "mismatch"
    assert [difference["field"] for difference in verified["differences"]] == ["report.result"]


def _forged(db: Session, report: dict[str, Any], kid: str) -> None:
    """What a table owner without the platform key can do: rewrite the frozen inputs and every
    hash, sign with a key of their own under ``kid``, and patch the audit entry and the link of
    the entry after it (the reviewer's probe)."""
    row = _row(db, report)
    changed = _answer_changed(row.frozen_inputs) | {"signer": "mallory"}
    documents = documents_named(db, changed)
    digest_of = report_digest(build_report(changed, documents.taxonomy, documents.settings))
    forger = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    payload = canonical_json({"iss": PUBLIC_URL, "report_id": row.id, "report_sha256": digest_of})
    headers = {"kid": kid, "typ": SIGNATURE_TYPE}
    jws = jwt.PyJWS().encode(payload.encode(), forger, algorithm="RS256", headers=headers)
    row.frozen_inputs, row.frozen_inputs_sha256 = changed, digest(changed)
    row.report_sha256, row.signed_by, row.signature, row.key_id = digest_of, "mallory", jws, kid
    entries = db.execute(select(AuditEntry).where(AuditEntry.action == "inspection.signed"))
    entry = next(e for e in entries.scalars() if e.details["report_id"] == row.id)
    entry.details = entry.details | {
        "report_sha256": digest_of,
        "frozen_inputs_sha256": row.frozen_inputs_sha256,
        "key_id": kid,
    }
    entry.hash = recomputed_hash(entry)
    following = db.get(AuditEntry, entry.seq + 1)
    assert following is not None
    following.prev_hash = entry.hash


def test_a_forgery_signed_with_a_key_of_its_own_is_a_mismatch_and_is_not_shown(
    client: TestClient, db: Session, report: dict[str, Any]
) -> None:
    signed_report(client, "D-LATER")
    with tampering(db):
        _forged(db, report, "an-old-key")

    verified = _verify(client, report)

    assert verified["status"] == "mismatch"
    assert verified["differences"] == [
        {"field": "report.signature", "stored": "unknown_key", "recomputed": None}
    ]
    assert error(_read(client, report))["code"] == "report_unreadable"


def test_a_forgery_naming_a_lost_key_can_only_be_unavailable_never_reproduced(
    app: FastAPI, client: TestClient, db: Session, report: dict[str, Any]
) -> None:
    """The documented limit: once a key is declared lost, its reports cannot be told from a
    forgery that claims it, so both answer ``key_unavailable``, never ``reproduced``."""
    signed_report(client, "D-LATER")
    lost = app.state.context.keys.kid
    _rotated(app, lose=True)
    with tampering(db):
        _forged(db, report, lost)

    assert _verify(client, report) == {"status": "key_unavailable", "differences": []}


def test_a_delegated_token_learns_what_differs_but_not_the_values(
    client: TestClient, db: Session, report: dict[str, Any]
) -> None:
    headers = delegated_by(client, OFFICER)
    with tampering(db):
        _column("signed_by", "mallory")(db, _row(db, report))

    verified = _verify(client, report, headers)

    assert verified["differences"] == [
        {"field": "report.signed_by", "stored": None, "recomputed": None}
    ]


def test_a_revision_names_the_report_and_hash_it_supersedes(
    client: TestClient, db: Session, report: dict[str, Any]
) -> None:
    revision = signed(client, data(revise(client, report)))
    with tampering(db):
        _column("report_sha256", "0" * 64)(db, _row(db, report))

    verified = _verify(client, revision)

    assert verified["differences"] == [
        {
            "field": "report.supersedes",
            "stored": [report["id"], "0" * 64],
            "recomputed": [report["id"], report["report_sha256"]],
        }
    ]


@pytest.mark.parametrize("tamper", [_reworded_with_its_audit_hash, _settings_reworded])
def test_a_report_whose_wording_changed_is_not_shown(
    client: TestClient, db: Session, report: dict[str, Any], tamper: Tamper
) -> None:
    with tampering(db):
        tamper(db, _row(db, report))

    assert error(_read(client, report))["code"] == "report_unreadable"
