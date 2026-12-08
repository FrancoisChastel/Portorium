"""Read the control group and the latest reports as of a time, for the pure statistics.

- ``members``: the control group, from the decision index's ``control_group`` with the signed
  reports' ``inspected_versions`` seam, so membership and non-response follow one definition
  (``docs/architecture.md``, "The unit of the control group");
- ``latest_reports``: each declaration's latest report signed by ``as_of``, read from the
  report row and three paths of its frozen inputs (the control performed, the findings and the
  taxonomy version), never the whole document;
- ``assemble``: one ``DeclarationRow`` per declaration that is a member or flagged.

Nothing here computes a figure. Reads only; every query takes ``as_of``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from portorium.errors import ReportUnreadable
from portorium.index.control_group import control_group
from portorium.outcomes.taxonomy import TaxonomyDocument
from portorium.outcomes.taxonomy_orm import TaxonomyVersion
from portorium.reports.latest import inspected_versions
from portorium.reports.orm import InspectionReport
from portorium.reports.results import is_material
from portorium.statistics.units import DeclarationRow, Flag, FlagKey, Member, Report


class _Finding(BaseModel):
    """What statistics read of a frozen finding: its type and severity."""

    model_config = ConfigDict(frozen=True, extra="ignore", strict=True)

    type: str
    severity: str


def members(session: Session, as_of: datetime) -> dict[str, Member]:
    """The control group as of ``as_of``, by declaration id."""
    return {
        item.declaration_id: Member(
            version=item.declaration_version,
            segment=item.segment,
            rate=item.rate,
            channel=item.channel,
            control_type=item.control_type,
            responded=item.result is not None,
        )
        for item in control_group(session, as_of, inspected_versions)
    }


def infraction_types(session: Session, versions: Iterable[int]) -> dict[int, frozenset[str]]:
    """The codes of the infraction types of each taxonomy version named."""
    wanted = sorted(set(versions))
    if not wanted:
        return {}
    rows = session.execute(
        select(TaxonomyVersion.version, TaxonomyVersion.document).where(
            TaxonomyVersion.version.in_(wanted)
        )
    )
    return {
        version: frozenset(
            kind.code for kind in TaxonomyDocument.model_validate(document).types if kind.infraction
        )
        for version, document in rows
    }


def findings_of(report_id: str, value: Any) -> list[_Finding]:
    """A report's frozen findings; an operator must examine a report whose findings do not
    read."""
    try:
        if not isinstance(value, list):
            raise TypeError
        return [_Finding.model_validate(item) for item in value]
    except (TypeError, ValidationError):
        raise ReportUnreadable(
            "A report's findings cannot be read. An operator has to examine it.",
            details={"report_id": report_id},
        ) from None


def _material(findings: list[_Finding], infractions: frozenset[str]) -> bool:
    return any(item.type in infractions and is_material(item.severity) for item in findings)


def latest_reports(session: Session, as_of: datetime) -> dict[str, Report]:
    """Each declaration's latest report signed by ``as_of``, by declaration id."""
    frozen = InspectionReport.frozen_inputs
    statement = inspected_versions(as_of).add_columns(
        InspectionReport.id,
        frozen[("draft", "details", "control_performed")].as_string(),
        frozen[("versions", "taxonomy")].as_integer(),
        frozen[("draft", "findings")],
    )
    rows = session.execute(statement).all()
    infractions = infraction_types(session, (row[5] for row in rows if row[5] is not None))
    reports = {}
    for declaration_id, version, result, report_id, performed, taxonomy, findings in rows:
        if performed is None or taxonomy not in infractions:
            raise ReportUnreadable(
                "A report's control or taxonomy cannot be read. An operator has to examine it.",
                details={"report_id": report_id},
            )
        material = _material(findings_of(report_id, findings), infractions[taxonomy])
        reports[declaration_id] = Report(version, result, performed, material)
    return reports


def assemble(
    drawn: Mapping[str, Member],
    flags: Mapping[str, Mapping[FlagKey, Flag]],
    reports: Mapping[str, Report],
) -> list[DeclarationRow]:
    """One row per declaration that is a member or flagged, by declaration id."""
    return [
        DeclarationRow(
            declaration_id=declaration_id,
            member=drawn.get(declaration_id),
            flags=flags.get(declaration_id, {}),
            report=reports.get(declaration_id),
        )
        for declaration_id in sorted(drawn.keys() | flags.keys())
    ]
