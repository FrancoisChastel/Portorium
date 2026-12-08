"""Verify a signed report.

The report is built again from its frozen inputs, by the builder version they name, with the
taxonomy and settings versions they name. Today's taxonomy, settings and code paths play no part.
Every check is made and every difference reported; their names are stable:

| Difference | What it says |
|---|---|
| ``report.inputs`` | The frozen inputs, or a document they name, cannot be read |
| ``report.report_builder_version`` | They name a builder this release does not have |
| ``report.frozen_inputs_sha256`` | The frozen inputs are not those whose hash the row records |
| ``report.report_sha256`` | The report they give is not the one whose hash the row records |
| ``report.<column>`` | A column that repeats the frozen inputs does not say what they say |
| ``report.supersedes`` | The revision it supersedes is not the report, or the hash, it names |
| ``report.signature`` | The signature is not the platform's over this report's id and hash |
| ``report.key_id`` | The row's key id is not the one the signature names |
| ``report.audit_entry`` | The ``inspection.signed`` entry is missing, altered or out of its chain |
| ``report.audit.<key>`` | The entry records another hash, head or revision than the row |
| ``report.chain`` | The inspection's events do not verify, or do not end at the report's head |
| ``report.inspection`` | The inspection is missing, or not signed at the report's head |
| ``report.taxonomy``, ``report.settings`` | That version's document is not the one audited |

A clean report whose key id is no longer published answers ``key_unavailable``: nothing can be
said of its signature, which is not a mismatch.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any, Literal

from cryptography.hazmat.primitives.asymmetric import rsa
from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from portorium.audit.orm import AuditEntry
from portorium.audit.service import linked
from portorium.canonical import digest
from portorium.configuration.service import ENTITY as SETTINGS
from portorium.configuration.service import get_version as get_settings_version
from portorium.decisions.binding import Difference
from portorium.errors import ApiError
from portorium.inspections import service as inspections
from portorium.inspections.chain import chain_status
from portorium.inspections.orm import Inspection
from portorium.outcomes.taxonomy_service import ENTITY as TAXONOMY
from portorium.outcomes.taxonomy_service import get_taxonomy
from portorium.reports import reading
from portorium.reports.builder import UnknownBuilder, build_report, builder_version, report_digest
from portorium.reports.model import Report
from portorium.reports.orm import InspectionReport
from portorium.reports.reads import documents_named
from portorium.reports.signature import check_signature, signed_key_id

PREFIX = "report"


class ReportVerificationOut(BaseModel):
    status: Literal["reproduced", "mismatch", "key_unavailable"]
    differences: list[Difference]


def _difference(name: str, stored: Any, recomputed: Any) -> Difference:
    return Difference(field=f"{PREFIX}.{name}", stored=stored, recomputed=recomputed)


def _plain(value: Any) -> Any:
    return value.isoformat() if isinstance(value, datetime) else value


def _columns(frozen: reading.FrozenInputs, report: Report) -> dict[str, Any]:
    """What each column that repeats the frozen inputs must hold."""
    signal = frozen.draft.details.intelligence
    return {
        **frozen.model_dump(
            include={
                "inspection_id",
                "revision",
                "declaration_id",
                "declaration_version",
                "decision_id",
                "controlling_decision_id",
                "office",
            }
        ),
        "supersedes": None if frozen.supersedes is None else frozen.supersedes.report_id,
        "result": report.result.code,
        "intelligence_category": None if signal is None else signal.category,
        "signed_by": frozen.signer,
        "signed_at": datetime.fromisoformat(frozen.times.signed_at),
        "last_sequence": frozen.head.last_sequence,
        "last_hash": frozen.head.last_hash,
        "report_builder_version": frozen.versions.report_builder,
    }


def _row_differences(
    session: Session, row: InspectionReport, frozen: reading.FrozenInputs, report: Report
) -> list[Difference]:
    differences = [
        _difference(name, _plain(getattr(row, name)), _plain(expected))
        for name, expected in _columns(frozen, report).items()
        if getattr(row, name) != expected
    ]
    named = frozen.supersedes
    previous = None if row.supersedes is None else session.get(InspectionReport, row.supersedes)
    stored = None if previous is None else (previous.id, previous.report_sha256)
    expected = None if named is None else (named.report_id, named.report_sha256)
    if stored != expected:
        differences.append(_difference("supersedes", stored, expected))
    return differences


def _rebuilt(
    session: Session, row: InspectionReport
) -> tuple[Report, reading.FrozenInputs] | Difference:
    stored = row.frozen_inputs
    try:
        documents = documents_named(session, stored)
        report = build_report(stored, documents.taxonomy, documents.settings)
        frozen = reading.FrozenInputs.model_validate(stored)
    except UnknownBuilder:
        return _difference("report_builder_version", builder_version(stored), None)
    except (ValueError, ValidationError, ApiError):
        return _difference("inputs", "unreadable", None)
    return report, frozen


def _input_differences(
    session: Session, row: InspectionReport
) -> tuple[list[Difference], reading.FrozenInputs | None]:
    differences = []
    if digest(row.frozen_inputs) != row.frozen_inputs_sha256:
        differences.append(
            _difference("frozen_inputs_sha256", row.frozen_inputs_sha256, digest(row.frozen_inputs))
        )
    rebuilt = _rebuilt(session, row)
    if isinstance(rebuilt, Difference):
        return [*differences, rebuilt], None
    report, frozen = rebuilt
    if report_digest(report) != row.report_sha256:
        differences.append(_difference("report_sha256", row.report_sha256, report_digest(report)))
    return [*differences, *_row_differences(session, row, frozen, report)], frozen


def bound(row: InspectionReport) -> dict[str, Any]:
    """What the audit entry ``inspection.signed`` records of a report."""
    return {
        "report_id": row.id,
        "revision": row.revision,
        "report_sha256": row.report_sha256,
        "frozen_inputs_sha256": row.frozen_inputs_sha256,
        "last_sequence": row.last_sequence,
        "last_hash": row.last_hash,
        "event_sha256": row.last_hash,
        "key_id": row.key_id,
    }


def _audit_differences(session: Session, row: InspectionReport) -> list[Difference]:
    entries = session.execute(
        select(AuditEntry)
        .where(
            AuditEntry.action == inspections.SIGNED,
            AuditEntry.entity_type == inspections.ENTITY,
            AuditEntry.entity_id == row.inspection_id,
        )
        .order_by(AuditEntry.seq)
    ).scalars()
    entry = next((item for item in entries if item.details.get("report_id") == row.id), None)
    if entry is None:
        return [_difference("audit_entry", "missing", None)]
    differences = [] if linked(session, entry) else [_difference("audit_entry", "altered", None)]
    for key, value in bound(row).items():
        if entry.details.get(key) != value:
            differences.append(_difference(f"audit.{key}", value, entry.details.get(key)))
    return differences


def _chain_differences(
    session: Session, row: InspectionReport, frozen: reading.FrozenInputs | None
) -> list[Difference]:
    inspection = session.get(Inspection, row.inspection_id)
    if inspection is None:
        return [_difference("inspection", "missing", None)]
    head = (row.last_sequence, row.last_hash)
    if frozen is not None:
        head = (frozen.head.last_sequence, frozen.head.last_hash)
    events = inspections.stored_events(session, row.inspection_id)
    status = chain_status(row.inspection_id, events, *head)
    last = events[-1] if events else None
    differences = []
    if not status.valid:
        differences.append(_difference("chain", status.first_invalid_sequence, None))
    elif last is None or last.kind != "signed" or last.payload.get("report_id") != row.id:
        differences.append(_difference("chain", len(events), None))
    found = (inspection.status, inspection.last_sequence, inspection.last_hash)
    if found != ("signed", *head):
        differences.append(_difference("inspection", list(found), ["signed", *head]))
    return differences


def _recorded_hash(session: Session, entity: str, version: int) -> str | None:
    """The document hash in the latest audit entry of that version that records one."""
    entries = session.execute(
        select(AuditEntry)
        .where(AuditEntry.entity_type == entity, AuditEntry.entity_id == str(version))
        .order_by(AuditEntry.seq.desc())
    ).scalars()
    hashes = (entry.details.get("document_sha256") for entry in entries)
    return next((value for value in hashes if value is not None), None)


def _document_differences(
    session: Session, frozen: reading.FrozenInputs | None
) -> list[Difference]:
    """The taxonomy and settings versions the report was built with still have the documents
    whose hashes their audit entries recorded."""
    if frozen is None:
        return []
    taxonomy = get_taxonomy(session, frozen.versions.taxonomy).document
    settings = get_settings_version(session, frozen.versions.settings).document
    checked = (
        ("taxonomy", TAXONOMY, frozen.versions.taxonomy, taxonomy),
        ("settings", SETTINGS, frozen.versions.settings, settings),
    )
    differences = []
    for name, entity, version, document in checked:
        recorded = _recorded_hash(session, entity, version)
        if digest(document) != recorded:
            differences.append(_difference(name, digest(document), recorded))
    return differences


def verify_report(
    session: Session, row: InspectionReport, public_keys: Mapping[str, rsa.RSAPublicKey]
) -> ReportVerificationOut:
    """Whether the stored report is intact and reproduced from its frozen inputs."""
    differences, frozen = _input_differences(session, row)
    differences += _audit_differences(session, row)
    differences += _chain_differences(session, row, frozen)
    differences += _document_differences(session, frozen)
    if signed_key_id(row.signature) != row.key_id:
        differences.append(_difference("key_id", row.key_id, signed_key_id(row.signature)))
    signature = check_signature(row.signature, public_keys, row.id, row.report_sha256)
    if signature == "invalid":
        differences.append(_difference("signature", "invalid", None))
    if differences:
        return ReportVerificationOut(status="mismatch", differences=differences)
    if signature == "key_unavailable":
        return ReportVerificationOut(status="key_unavailable", differences=[])
    return ReportVerificationOut(status="reproduced", differences=[])
