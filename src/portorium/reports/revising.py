"""Correct a signed report: open a new draft of its inspection, the next revision.

A signed report never changes. A correction after signing opens a new inspection draft, revision
``n + 1``, seeded from the frozen state of the latest revision: its first event,
``opened_as_revision``, carries that draft and names the report it corrects, with its hash and the
reason. It is of the same declaration version, follows the same controlling decision, and keeps
the taxonomy, settings and policy versions the report was signed under, so every finding still
reads as it did. Signing it produces report revision ``n + 1``, which ``supersedes`` revision
``n``; both are kept.

Any officer may revise (``outcomes:record``), within their office, and becomes the owner of the
new draft. Only the latest revision can be revised, and a declaration has one draft at a time.
Opening a revision is audited (``inspection.revision_opened``).
"""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from portorium.auth.principal import Principal
from portorium.auth.report_keys import ReportKeys
from portorium.errors import ReportSuperseded, ReportUnreadable
from portorium.inspections import service as inspections
from portorium.inspections.events import OpenedAsRevision
from portorium.inspections.orm import Inspection
from portorium.inspections.starting import refuse_a_second_draft, store_opened
from portorium.inspections.state import Revises
from portorium.reports.frozen import DRAFT_FIELDS
from portorium.reports.orm import InspectionReport
from portorium.reports.reads import get_report, latest_of, readable

_OPENED_ON = (
    "decision_id",
    "controlling_decision_id",
    "declaration_id",
    "declaration_version",
    "office",
    "control_type",
    "opening",
)


def _lock(session: Session, row: InspectionReport) -> None:
    """Two officers revising the same report are served one after the other."""
    statement = (
        select(Inspection.id)
        .where(Inspection.id == row.inspection_id)
        .with_for_update(key_share=True)
    )
    session.execute(statement)


def revision_of(row: InspectionReport, reason: str) -> OpenedAsRevision:
    """The first event of the draft that corrects ``row``. Raises ``ValidationError`` when its
    frozen inputs do not read as an inspection's state."""
    frozen: dict[str, Any] = row.frozen_inputs
    versions = frozen["versions"]
    return OpenedAsRevision.model_validate(
        {
            **{name: frozen[name] for name in _OPENED_ON},
            "taxonomy_version": versions["taxonomy"],
            "settings_version": versions["settings"],
            "policy_version": versions["policy"],
            "revision": row.revision + 1,
            "revises": Revises(report_id=row.id, report_sha256=row.report_sha256, reason=reason),
            "draft": {
                name: frozen["draft"][name] for name in DRAFT_FIELDS if name in frozen["draft"]
            },
        }
    )


def revise(
    session: Session, report_id: str, principal: Principal, reason: str, keys: ReportKeys
) -> inspections.Loaded:
    """Open the next revision of the declaration's report, owned by the caller."""
    row = get_report(session, report_id, principal.office)
    _lock(session, row)
    latest = latest_of(session, row.declaration_id)
    if latest is not None and latest.id != row.id:
        raise ReportSuperseded(
            "Only the latest revision of a report can be revised.",
            details={"report_id": latest.id},
        )
    refuse_a_second_draft(session, row.declaration_id)
    readable(session, row, keys)
    try:
        payload = revision_of(row, reason)
    except (ValidationError, KeyError, TypeError):
        raise ReportUnreadable(
            "This report's frozen inputs cannot seed a revision. An operator has to examine it.",
            details={"report_id": row.id},
        ) from None
    details = {
        "revision": payload.revision,
        "revises": row.id,
        "report_sha256": row.report_sha256,
        "reason": reason,
    }
    opened = store_opened(session, payload, principal.subject, inspections.REVISION_OPENED, details)
    return inspections.load(session, opened.id)
