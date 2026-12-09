"""Fit what a plugin proposes to a finding type: the line it names and the values it pre-fills.

A signal provider's proposals (``opening``) and the text-to-finding plugin's candidates
(``suggestions``) are checked the same way, against the finding taxonomy the inspection was
opened with: a line the declaration does not have, or a line on a type that is not about one, is
dropped; so is a pre-filled value for a field the type does not declare, or one that does not fit
its field. What is kept is in the canonical form finding fields hold.

Pure: values in, values out.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping

from portorium.inspections.state import DropReason
from portorium.inspections.values import FieldInput, field_value
from portorium.outcomes.taxonomy import LINE_NO, FindingType


def fitted_line(
    kind: FindingType, line_no: int | None, lines: Collection[int]
) -> tuple[int | None, DropReason | None]:
    """The line, or ``None`` and why it was dropped."""
    if line_no is None:
        return None, None
    if not kind.is_line_level:
        return None, "not_line_level"
    if line_no not in lines:
        return None, "no_such_line"
    return line_no, None


def fitted_prefill(
    kind: FindingType, prefill: Mapping[str, FieldInput]
) -> tuple[dict[str, str], list[tuple[str, DropReason]]]:
    """The pre-filled values that fit, canonical, and each field dropped with why, in order.

    The line is not a pre-fill: a ``line_no`` among them is a field the type does not declare
    here."""
    fields = {item.name: item for item in kind.fields if item.name != LINE_NO}
    kept: dict[str, str] = {}
    lost: list[tuple[str, DropReason]] = []
    for name, value in prefill.items():
        target = fields.get(name)
        if target is None:
            lost.append((name, "undeclared_field"))
            continue
        try:
            kept[name] = field_value(target, value)
        except ValueError:
            lost.append((name, "invalid_value"))
    return kept, lost
