"""Signed reports over HTTP.

Signing and revising need ``outcomes:record``; reading and verifying need ``outcomes:read``. A
caller whose token names an office reaches only that office's reports. A delegated token reads
reports with the officer who signed withheld. The intelligence list is for analysts: it needs
``rules:read`` and is never shown to an officer (``decisions:instruct``), whatever other roles
they hold. See ``docs/reports.md``.
"""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from portorium.auth.dependencies import require
from portorium.auth.permissions import Permission
from portorium.auth.principal import Principal
from portorium.context import ContextDep
from portorium.db import SessionDep, utcnow
from portorium.decisions.binding import Difference
from portorium.decisions.service import get_decision
from portorium.declarations.models import Identifier
from portorium.envelope import Envelope, page_meta
from portorium.errors import Forbidden, InvalidRequest, OutsideOffice, ReportUnreadable
from portorium.inspections.api import inspection_out
from portorium.inspections.values import Note
from portorium.inspections.views import InspectionOut
from portorium.reports import latest, reads, revising, signing
from portorium.reports.orm import InspectionReport
from portorium.reports.render import LanguageNotEnabled, render
from portorium.reports.verification import ReportVerificationOut, verify_report
from portorium.reports.views import (
    IntelligenceItem,
    ReportOut,
    ReportSummary,
    intelligence_item,
    report_out,
    summary_of,
)
from portorium.schemas import MAX_INT32

router = APIRouter(tags=["reports"])
logger = logging.getLogger(__name__)

Recorder = Annotated[Principal, Depends(require(Permission.OUTCOMES_RECORD))]
Reader = Annotated[Principal, Depends(require(Permission.OUTCOMES_READ))]
Analyst = Annotated[Principal, Depends(require(Permission.RULES_READ))]
Id = Annotated[str, Path(min_length=1, max_length=36)]
Language = Annotated[str | None, Query(min_length=2, max_length=35)]


class SignIn(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    expected_sequence: Annotated[int, Field(ge=0, le=MAX_INT32)]


class ReviseIn(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    reason: Note


def _out(
    session: Session,
    row: InspectionReport,
    read: reads.Readable,
    principal: Principal,
    language: str | None = None,
) -> ReportOut:
    report, documents = read.report, read.documents
    chosen = language or documents.settings.report_language
    try:
        rendering = render(report, documents.taxonomy, documents.settings, chosen)
    except LanguageNotEnabled as problem:
        message = str(problem)
        raise InvalidRequest(message, details=[{"path": "lang", "message": message}]) from None
    except ValueError:
        raise ReportUnreadable(
            "This report cannot be rendered. An operator has to examine it.",
            details={"report_id": row.id},
        ) from None
    superseded_by = reads.superseded_by(session, row)
    return report_out(row, superseded_by, report, rendering, principal, read.signature)


def _summaries(rows: list[InspectionReport], principal: Principal) -> list[ReportSummary]:
    following = {row.supersedes: row.id for row in rows if row.supersedes is not None}
    return [summary_of(row, following.get(row.id), principal) for row in rows]


@router.post("/v1/inspections/{inspection_id}/sign", status_code=201)
def sign(
    inspection_id: Id, body: SignIn, principal: Recorder, session: SessionDep, context: ContextDep
) -> Envelope[ReportOut]:
    """Sign the inspection into its report: only its owner, only when it is open and nothing
    blocks it (``409 inspection_blocked`` lists what does)."""
    row, report = signing.sign(
        session, inspection_id, principal, body.expected_sequence, context.keys
    )
    documents = reads.documents_named(session, row.frozen_inputs)
    read = reads.Readable(report, documents, "valid")
    return Envelope(data=_out(session, row, read, principal))


@router.post("/v1/reports/{report_id}/revise", status_code=201)
def revise(
    report_id: Id, body: ReviseIn, principal: Recorder, session: SessionDep, context: ContextDep
) -> Envelope[InspectionOut]:
    """Open the next revision of the report: a new draft of its inspection, seeded from it."""
    loaded = revising.revise(session, report_id, principal, body.reason, context.report_keys)
    return Envelope(data=inspection_out(session, loaded, principal))


@router.post("/v1/reports/{report_id}/verify")
def verify(
    report_id: Id, principal: Reader, session: SessionDep, context: ContextDep
) -> Envelope[ReportVerificationOut]:
    """Build the report again from its frozen inputs and check its hashes, its signature, its
    audit entry and its inspection's chain."""
    row = reads.get_report(session, report_id, principal.office)
    outcome = verify_report(session, row, context.report_keys)
    if principal.delegated_plugin is not None:
        hidden = [
            Difference(field=item.field, stored=None, recomputed=None)
            for item in outcome.differences
        ]
        outcome = outcome.model_copy(update={"differences": hidden})
    return Envelope(data=outcome)


@router.get("/v1/reports/{report_id}")
def get_report(
    report_id: Id,
    principal: Reader,
    session: SessionDep,
    context: ContextDep,
    lang: Language = None,
) -> Envelope[ReportOut]:
    """The report, rendered in ``lang`` (by default the official report language)."""
    row = reads.get_report(session, report_id, principal.office)
    read = reads.readable(session, row, context.report_keys)
    return Envelope(data=_out(session, row, read, principal, lang))


@router.get("/v1/reports")
def list_reports(
    declaration_id: Annotated[Identifier, Query()], principal: Reader, session: SessionDep
) -> Envelope[list[ReportSummary]]:
    """Every revision of a declaration's report, the first first."""
    rows = reads.reports_of(session, declaration_id, principal.office)
    return Envelope(data=_summaries(rows, principal))


@router.get("/v1/decisions/{decision_id}/reports")
def reports_of_decision(
    decision_id: Id, principal: Reader, session: SessionDep
) -> Envelope[list[ReportSummary]]:
    """The reports of the declaration this decision is about, whatever its version."""
    decision = get_decision(session, decision_id, principal.office)
    rows = reads.reports_of(session, decision.declaration_id, principal.office)
    return Envelope(data=_summaries(rows, principal))


@router.get("/v1/intelligence")
def list_intelligence(
    principal: Analyst,
    session: SessionDep,
    as_of: Annotated[AwareDatetime | None, Query()] = None,
    office: Annotated[Identifier | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=MAX_INT32)] = 0,
) -> Envelope[list[IntelligenceItem]]:
    """The intelligence signals of each declaration's latest report as of ``as_of`` (now by
    default), oldest signed first."""
    if principal.has(Permission.DECISIONS_INSTRUCT):
        raise Forbidden("Intelligence signals are not shown to officers.")
    if principal.office is not None and office not in (None, principal.office):
        raise OutsideOffice("Your token is for another office.")
    moment = as_of or utcnow()
    rows, total = latest.intelligence(session, moment, principal.office or office, limit, offset)
    return Envelope(data=[_signal(row) for row in rows], meta=page_meta(total, limit, offset))


def _signal(row: InspectionReport) -> IntelligenceItem:
    try:
        return intelligence_item(row)
    except ValueError:
        logger.error("report_unreadable", extra={"report_id": row.id, "problem": "intelligence"})
        raise ReportUnreadable(
            "A report's intelligence signal cannot be read. An operator has to examine it.",
            details={"report_id": row.id},
        ) from None
