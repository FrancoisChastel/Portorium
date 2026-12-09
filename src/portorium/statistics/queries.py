"""Read the control group and the latest reports as of a time, for the pure statistics.

- ``members``: the control group, from the decision index's ``control_group`` with the signed
  reports' ``inspected_versions`` seam (``docs/architecture.md``, "The unit of the control
  group"), each with the random control type of the policy it was drawn under and every version
  decided by ``as_of`` with its rule set and policy version;
- ``latest_reports``: each declaration's latest report signed by ``as_of``, read from the report
  row and three paths of its frozen inputs (``reports.paths``): the control performed, the
  findings and the taxonomy version, never the whole document. A report built by a builder whose
  paths are not known is refused, never read;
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

from portorium.decisions.policy import PolicyDocument
from portorium.errors import ReportUnreadable
from portorium.index.control_group import control_group
from portorium.index.orm import DecisionFact
from portorium.outcomes.taxonomy import TaxonomyDocument
from portorium.outcomes.taxonomy_orm import TaxonomyVersion
from portorium.reports import paths
from portorium.reports.latest import inspected_versions
from portorium.reports.orm import InspectionReport
from portorium.reports.results import is_material
from portorium.statistics.units import Decided, DeclarationRow, Flag, FlagKey, Member, Report


class _Finding(BaseModel):
    """What statistics read of a frozen finding: its type and severity."""

    model_config = ConfigDict(frozen=True, extra="ignore", strict=True)

    type: str
    severity: str


def unreadable(report_id: str, what: str) -> ReportUnreadable:
    return ReportUnreadable(
        f"A report's {what} cannot be read. An operator has to examine it.",
        details={"report_id": report_id},
    )


def _decided(session: Session, as_of: datetime) -> dict[str, tuple[Decided, ...]]:
    """Every version decided by ``as_of`` of each declaration selected by then."""
    facts = DecisionFact
    drawn = select(facts.declaration_id).where(facts.selected.is_(True), facts.decided_at <= as_of)
    rows = session.execute(
        select(
            facts.declaration_id, facts.declaration_version, facts.rule_set_id, facts.policy_version
        )
        .where(facts.decided_at <= as_of, facts.declaration_id.in_(drawn))
        .order_by(facts.declaration_id, facts.declaration_version)
    )
    decided: dict[str, list[Decided]] = {}
    for declaration_id, version, rule_set, policy_version in rows:
        decided.setdefault(declaration_id, []).append(Decided(version, rule_set, policy_version))
    return {declaration_id: tuple(items) for declaration_id, items in decided.items()}


def members(
    session: Session, as_of: datetime, known: Mapping[int, PolicyDocument]
) -> dict[str, Member]:
    """The control group as of ``as_of``, by declaration id. ``known`` are the policies
    decisions were taken under."""
    decided = _decided(session, as_of)
    found = {}
    for item in control_group(session, as_of, inspected_versions):
        policy = known.get(item.policy_version)
        found[item.declaration_id] = Member(
            version=item.declaration_version,
            segment=item.segment,
            rate=item.rate,
            channel=item.channel,
            control_type=item.control_type,
            random_control_type="" if policy is None else policy.random.control_type,
            decided=decided.get(item.declaration_id, ()),
        )
    return found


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
        raise unreadable(report_id, "findings") from None


def _material_irregularity(findings: list[_Finding], infractions: frozenset[str]) -> bool:
    return any(item.type in infractions and is_material(item.severity) for item in findings)


def check_builder(report_id: str, builder_version: int) -> None:
    if not paths.readable(builder_version):
        raise ReportUnreadable(
            "A report was built by a report builder whose frozen inputs statistics do not read.",
            details={"report_id": report_id, "report_builder_version": builder_version},
        )


def latest_reports(session: Session, as_of: datetime) -> dict[str, Report]:
    """Each declaration's latest report signed by ``as_of``, by declaration id."""
    frozen = InspectionReport.frozen_inputs
    statement = inspected_versions(as_of).add_columns(
        InspectionReport.id,
        InspectionReport.report_builder_version,
        frozen[paths.CONTROL_PERFORMED].as_string(),
        frozen[paths.TAXONOMY_VERSION].as_integer(),
        frozen[paths.FINDINGS],
    )
    rows = session.execute(statement).all()
    infractions = infraction_types(session, (row[6] for row in rows if row[6] is not None))
    reports = {}
    for declaration_id, version, result, report_id, builder, performed, taxonomy, findings in rows:
        check_builder(report_id, builder)
        if performed is None or taxonomy not in infractions:
            raise unreadable(report_id, "control or taxonomy")
        material = _material_irregularity(findings_of(report_id, findings), infractions[taxonomy])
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
