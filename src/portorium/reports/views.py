"""What the API returns about signed reports.

A report never holds anything about the random draw: it is written from the inspection, which
embeds only the officer view of its decision (ADR 0013). A token delegated to an assistant reads
reports with the officer who signed withheld (``null``), in the report and beside it.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from portorium.auth.keys import SIGNING_ALGORITHM
from portorium.auth.principal import Principal
from portorium.reports import reading
from portorium.reports.model import Report
from portorium.reports.orm import InspectionReport
from portorium.reports.render import RenderedReport
from portorium.reports.results import Result


class SignatureOut(BaseModel):
    """How to check the report: see ``docs/reports.md``."""

    algorithm: str
    key_id: str
    """The ``kid`` of the platform key in ``GET /.well-known/jwks.json``."""
    jws: str
    """A compact JWS over ``{"iss", "report_id", "report_sha256"}``."""
    report_sha256: str
    status: Literal["valid", "key_unavailable"]
    """Checked when the report was read: ``key_unavailable`` when its key was declared lost."""


class ReportSummary(BaseModel):
    id: str
    inspection_id: str
    revision: int
    supersedes: str | None
    superseded_by: str | None
    declaration_id: str
    declaration_version: int
    """The version inspected."""
    office: str
    result: Result
    signed_at: datetime
    signed_by: str | None
    """Withheld from a delegated token."""
    report_sha256: str


class ReportOut(ReportSummary):
    frozen_inputs_sha256: str
    report_builder_version: int
    report: Report
    """The signed report: codes and values."""
    rendering: RenderedReport
    """Its words in the language asked for."""
    official: bool
    """Whether ``rendering`` is in the official report language; otherwise a courtesy
    translation of the same report."""
    signature: SignatureOut


class IntelligenceItem(BaseModel):
    report_id: str
    declaration_id: str
    declaration_version: int
    office: str
    signed_at: datetime
    category: str
    note: str


def withheld(principal: Principal, subject: str) -> str | None:
    """Subjects are withheld from tokens delegated to an assistant."""
    return None if principal.delegated_plugin is not None else subject


def summary_of(
    row: InspectionReport, superseded_by: str | None, principal: Principal
) -> ReportSummary:
    return ReportSummary.model_validate(
        {
            "id": row.id,
            "inspection_id": row.inspection_id,
            "revision": row.revision,
            "supersedes": row.supersedes,
            "superseded_by": superseded_by,
            "declaration_id": row.declaration_id,
            "declaration_version": row.declaration_version,
            "office": row.office,
            "result": row.result,
            "signed_at": row.signed_at,
            "signed_by": withheld(principal, row.signed_by),
            "report_sha256": row.report_sha256,
        }
    )


def report_out(
    row: InspectionReport,
    superseded_by: str | None,
    report: Report,
    rendering: RenderedReport,
    principal: Principal,
    signature: Literal["valid", "key_unavailable"],
) -> ReportOut:
    header = report.header
    shown = report.model_copy(
        update={"header": header.model_copy(update={"officer": withheld(principal, row.signed_by)})}
    )
    return ReportOut(
        **summary_of(row, superseded_by, principal).model_dump(),
        frozen_inputs_sha256=row.frozen_inputs_sha256,
        report_builder_version=row.report_builder_version,
        report=shown,
        rendering=rendering,
        official=rendering.official,
        signature=SignatureOut(
            algorithm=SIGNING_ALGORITHM,
            key_id=row.key_id,
            jws=row.signature,
            report_sha256=row.report_sha256,
            status=signature,
        ),
    )


def intelligence_item(row: InspectionReport) -> IntelligenceItem:
    """The signal of a report that has one; ``ValueError`` when its frozen inputs do not."""
    signal = reading.FrozenInputs.model_validate(row.frozen_inputs).draft.details.intelligence
    if signal is None:
        raise ValueError("The report carries no intelligence signal.")
    return IntelligenceItem(
        report_id=row.id,
        declaration_id=row.declaration_id,
        declaration_version=row.declaration_version,
        office=row.office,
        signed_at=row.signed_at,
        category=signal.category,
        note=signal.note,
    )
