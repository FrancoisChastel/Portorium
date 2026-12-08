"""Read signed reports.

A report is read by building it again from its frozen inputs, with the taxonomy and settings
versions they name. The result must have the hash that was signed, and the signature must be a
trusted key's over it (or name a key the deployment declared lost): a report that fails is
refused (``409 report_unreadable``) and logged, and ``POST /v1/reports/{id}/verify`` says what
differs. A caller whose token names an office sees only
that office's reports; another office's report is not found.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from portorium.auth.report_keys import ReportKeys
from portorium.canonical import digest
from portorium.configuration.document import SettingsDocument
from portorium.configuration.service import get_version as get_settings_version
from portorium.errors import ApiError, NotFound, ReportUnreadable
from portorium.outcomes.taxonomy import TaxonomyDocument
from portorium.outcomes.taxonomy_service import get_taxonomy
from portorium.reports.builder import build_report, report_digest
from portorium.reports.model import Report
from portorium.reports.orm import InspectionReport
from portorium.reports.signature import check_signature

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Documents:
    """The taxonomy and the settings a report was signed under, with the hashes of the documents
    as stored."""

    taxonomy: TaxonomyDocument
    settings: SettingsDocument
    taxonomy_sha256: str
    settings_sha256: str


def get_report(session: Session, report_id: str, office: str | None) -> InspectionReport:
    statement = select(InspectionReport).where(InspectionReport.id == report_id)
    if office is not None:
        statement = statement.where(InspectionReport.office == office)
    row = session.execute(statement).scalar_one_or_none()
    if row is None:
        raise NotFound(f"Report {report_id} does not exist.")
    return row


def reports_of(session: Session, declaration_id: str, office: str | None) -> list[InspectionReport]:
    """Every revision of a declaration's report, the first first."""
    statement = (
        select(InspectionReport)
        .where(InspectionReport.declaration_id == declaration_id)
        .order_by(InspectionReport.revision)
    )
    if office is not None:
        statement = statement.where(InspectionReport.office == office)
    return list(session.execute(statement).scalars())


def latest_of(session: Session, declaration_id: str) -> InspectionReport | None:
    statement = (
        select(InspectionReport)
        .where(InspectionReport.declaration_id == declaration_id)
        .order_by(InspectionReport.revision.desc())
        .limit(1)
    )
    return session.execute(statement).scalar_one_or_none()


def superseded_by(session: Session, row: InspectionReport) -> str | None:
    statement = select(InspectionReport.id).where(InspectionReport.supersedes == row.id)
    return session.execute(statement).scalar_one_or_none()


def documents_at(session: Session, taxonomy_version: int, settings_version: int) -> Documents:
    """Those versions' documents. Raises ``NotFound`` when one does not exist."""
    taxonomy = get_taxonomy(session, taxonomy_version).document
    settings = get_settings_version(session, settings_version).document
    return Documents(
        TaxonomyDocument.model_validate(taxonomy),
        SettingsDocument.model_validate(settings),
        digest(taxonomy),
        digest(settings),
    )


def documents_named(session: Session, frozen: Mapping[str, Any]) -> Documents:
    """The taxonomy and settings versions the frozen inputs name. Raises ``ValueError`` when they
    name none, and ``NotFound`` when a version does not exist."""
    versions = frozen.get("versions")
    if not isinstance(versions, Mapping):
        raise ValueError("The frozen inputs name no versions.")
    taxonomy, settings = versions.get("taxonomy"), versions.get("settings")
    if not isinstance(taxonomy, int) or not isinstance(settings, int):
        raise ValueError("The frozen inputs name no taxonomy or settings version.")
    return documents_at(session, taxonomy, settings)


def changed_documents(documents: Documents, report: Report) -> list[str]:
    """The documents that are no longer those whose hashes the report holds: ``taxonomy``,
    ``settings``, or neither."""
    versions = report.header.versions
    hashes = {
        "taxonomy": (documents.taxonomy_sha256, versions.taxonomy_sha256),
        "settings": (documents.settings_sha256, versions.settings_sha256),
    }
    return [name for name, (stored, signed) in hashes.items() if stored != signed]


def _unreadable(row: InspectionReport, problem: str) -> ReportUnreadable:
    logger.error("report_unreadable", extra={"report_id": row.id, "problem": problem})
    return ReportUnreadable(
        "This report does not verify as it was signed. An operator has to examine it; "
        "its verification says what differs.",
        details={"report_id": row.id},
    )


@dataclass(frozen=True, slots=True)
class Readable:
    report: Report
    documents: Documents
    signature: Literal["valid", "key_unavailable"]


def readable(session: Session, row: InspectionReport, keys: ReportKeys) -> Readable:
    """The report built again from the row's frozen inputs, with the documents they name,
    provided it is the report whose hash was signed, by a trusted key or one declared lost."""
    try:
        documents = documents_named(session, row.frozen_inputs)
        report = build_report(row.frozen_inputs, documents.taxonomy, documents.settings)
    except (ValueError, ValidationError, ApiError):
        raise _unreadable(row, "inputs_unreadable") from None
    if digest(row.frozen_inputs) != row.frozen_inputs_sha256:
        raise _unreadable(row, "inputs_changed")
    if report_digest(report) != row.report_sha256:
        raise _unreadable(row, "report_changed")
    if changed_documents(documents, report):
        raise _unreadable(row, "documents_changed")
    checked = check_signature(
        row.signature, keys.public_keys(), keys.lost, row.id, row.report_sha256
    )
    if checked == "valid" or checked == "key_unavailable":
        return Readable(report, documents, checked)
    raise _unreadable(row, f"signature_{checked}")
