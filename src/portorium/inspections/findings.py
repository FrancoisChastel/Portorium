"""Build a finding from what its source fills in and what the officer gives, against the taxonomy.

Whatever the source fills in (a correction, an automatic finding) is locked: the officer sees
where it came from and cannot change it. The officer gives the other values, may leave fields for
the risk office instead of filling them, and may change the severity. A value that does not fit
its field, a field the type does not have, or a line on a type that is not line-level is refused.
A required field left empty, a line that does not exist and conflicts are not refused: a draft may
be incomplete, and ``checks`` reports them.

Pure: values in, values out.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from portorium.errors import InvalidRequest
from portorium.inspections.state import Finding, FindingDecision, Provenance
from portorium.inspections.values import FieldInput, field_value
from portorium.outcomes.taxonomy import LINE_NO, FindingType, Severity, TaxonomyDocument


@dataclass(frozen=True, slots=True)
class Draft:
    """What the officer gives for a finding."""

    line_no: int | None = None
    fields: Mapping[str, FieldInput] = field(default_factory=dict)
    left_for_risk_office: Sequence[str] = ()
    severity: Severity | None = None


@dataclass(frozen=True, slots=True)
class Source:
    """What a finding's source fills in, and how the finding came to be."""

    provenance: Provenance
    decision: FindingDecision
    line_no: int | None = None
    values: Mapping[str, str] = field(default_factory=dict)


def _refused(message: str) -> InvalidRequest:
    return InvalidRequest(message, details=[{"path": "event", "message": message}])


def finding_type(taxonomy: TaxonomyDocument, code: str) -> FindingType:
    kind = next((kind for kind in taxonomy.types if kind.code == code), None)
    if kind is None:
        raise _refused(f"The finding taxonomy has no type {code}.")
    return kind


def _line(kind: FindingType, draft: Draft, source: Source) -> tuple[int | None, bool]:
    """The finding's line, and whether it is locked by the source."""
    if not kind.is_line_level:
        if draft.line_no is not None:
            raise _refused(f"Type {kind.code} is not about a line, so it takes no line_no.")
        return None, False
    if source.line_no is None:
        return draft.line_no, False
    if draft.line_no not in (None, source.line_no):
        raise _refused(f"line_no was filled in from the finding's source; it is {source.line_no}.")
    return source.line_no, True


def _values(kind: FindingType, draft: Draft, source: Source) -> dict[str, str]:
    fields = {item.name: item for item in kind.fields if item.name != LINE_NO}
    values = {name: value for name, value in source.values.items() if name in fields}
    for name, given in draft.fields.items():
        target = fields.get(name)
        if target is None:
            raise _refused(f"Type {kind.code} has no field '{name}'.")
        try:
            value = field_value(target, given)
        except ValueError as problem:
            raise _refused(f"Field '{name}' {problem}.") from None
        if name in values and values[name] != value:
            raise _refused(f"Field '{name}' was filled in from the finding's source.")
        values[name] = value
    return values


def _left(
    kind: FindingType, draft: Draft, values: Mapping[str, str], line: int | None
) -> list[str]:
    names = {item.name for item in kind.fields}
    left = list(dict.fromkeys(draft.left_for_risk_office))
    for name in left:
        if name not in names:
            raise _refused(f"Type {kind.code} has no field '{name}' to leave.")
        if name in values or (name == LINE_NO and line is not None):
            raise _refused(
                f"Field '{name}' is filled in, so it cannot be left for the risk office."
            )
    return left


def build_finding(
    taxonomy: TaxonomyDocument, finding_id: str, code: str, draft: Draft, source: Source
) -> Finding:
    """A finding of type ``code``, or ``InvalidRequest`` saying what does not fit."""
    kind = finding_type(taxonomy, code)
    line_no, line_locked = _line(kind, draft, source)
    values = _values(kind, draft, source)
    locked = sorted(name for name in source.values if name in values)
    return Finding(
        id=finding_id,
        type=kind.code,
        line_no=line_no,
        fields=values,
        left_for_risk_office=_left(kind, draft, values, line_no),
        severity=draft.severity or kind.severity,
        locked=[LINE_NO, *locked] if line_locked else locked,
        provenance=source.provenance,
        decision=source.decision,
    )


def updated_finding(taxonomy: TaxonomyDocument, finding: Finding, draft: Draft) -> Finding:
    """``finding`` with the officer's values replaced by ``draft``; what is locked stays."""
    locked = set(finding.locked)
    source = Source(
        provenance=finding.provenance,
        decision=finding.decision,
        line_no=finding.line_no if LINE_NO in locked else None,
        values={name: value for name, value in finding.fields.items() if name in locked},
    )
    return build_finding(taxonomy, finding.id, finding.type, draft, source)
