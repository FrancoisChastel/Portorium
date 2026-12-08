"""Read signed reports.

A report is read by building it again from its frozen inputs, with the taxonomy and settings
versions they name, and the result must have the hash that was signed: a report whose frozen
inputs no longer give it is refused (``409 report_unreadable``) and logged, and
``POST /v1/reports/{id}/verify`` says what differs. A caller whose token names an office sees only
that office's reports; another office's report is not found.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from portorium.canonical import digest
from portorium.configuration.document import SettingsDocument
from portorium.configuration.service import get_version as get_settings_version
from portorium.errors import ApiError, NotFound, ReportUnreadable
from portorium.outcomes.taxonomy import TaxonomyDocument
from portorium.outcomes.taxonomy_service import get_taxonomy
from portorium.reports.builder import build_report, report_digest
from portorium.reports.model import Report
from portorium.reports.orm import InspectionReport

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Documents:
    """The taxonomy and the settings a report was signed under."""

    taxonomy: TaxonomyDocument
    settings: SettingsDocument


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


def documents_named(session: Session, frozen: Mapping[str, Any]) -> Documents:
    """The taxonomy and settings versions the frozen inputs name. Raises ``ValueError`` when they
    name none, and ``NotFound`` when a version does not exist."""
    versions = frozen.get("versions")
    if not isinstance(versions, Mapping):
        raise ValueError("The frozen inputs name no versions.")
    taxonomy, settings = versions.get("taxonomy"), versions.get("settings")
    if not isinstance(taxonomy, int) or not isinstance(settings, int):
        raise ValueError("The frozen inputs name no taxonomy or settings version.")
    return Documents(
        TaxonomyDocument.model_validate(get_taxonomy(session, taxonomy).document),
        SettingsDocument.model_validate(get_settings_version(session, settings).document),
    )


def _unreadable(row: InspectionReport, problem: str) -> ReportUnreadable:
    logger.error("report_unreadable", extra={"report_id": row.id, "problem": problem})
    return ReportUnreadable(
        "This report's frozen inputs no longer give the report that was signed. "
        "An operator has to examine it.",
        details={"report_id": row.id},
    )


def readable(session: Session, row: InspectionReport) -> tuple[Report, Documents]:
    """The report built again from the row's frozen inputs, with the documents they name,
    provided it is the report whose hash was signed."""
    try:
        documents = documents_named(session, row.frozen_inputs)
        report = build_report(row.frozen_inputs, documents.taxonomy, documents.settings)
    except (ValueError, ValidationError, ApiError):
        raise _unreadable(row, "inputs_unreadable") from None
    if digest(row.frozen_inputs) != row.frozen_inputs_sha256:
        raise _unreadable(row, "inputs_changed")
    if report_digest(report) != row.report_sha256:
        raise _unreadable(row, "report_changed")
    return report, documents
