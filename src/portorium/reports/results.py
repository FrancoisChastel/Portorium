"""The result of an inspection, from its findings or as the officer declared it.

- With no declared outcome, the result follows from the accepted findings: ``irregularity`` when
  any of them is of a type the taxonomy marks as an infraction, ``compliant`` otherwise (no
  finding, or only findings that are not infractions).
- ``inconclusive`` and ``not_performed`` are the officer's explicit choice, with a reason code and
  a note. An inspection not performed carries no evidence (``not_performed_with_evidence`` blocks
  signing), and an inconclusive one no infraction (``inconclusive_with_infraction``), so a signed
  ``not_performed`` has no finding and a signed ``inconclusive`` no infraction.

Each finding keeps its severity. A finding is **material** when its severity is ``medium`` or
``high``, so material findings can be counted apart from minor ones, whatever the result.

Pure: values in, values out.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict

Result = Literal["compliant", "irregularity", "inconclusive", "not_performed"]
RESULTS: tuple[str, ...] = get_args(Result)
MATERIAL_SEVERITIES = frozenset({"medium", "high"})


@dataclass(frozen=True, slots=True)
class Counted:
    """What the result needs to know of a finding."""

    id: str
    type: str
    severity: str


@dataclass(frozen=True, slots=True)
class Choice:
    """A result the officer declared, with its reason code and note."""

    result: Result
    reason: str
    note: str


class ResultOut(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    code: Result
    declared: bool
    """``true`` when the officer chose it; otherwise it follows from the findings."""
    reason: str | None
    note: str | None
    infractions: list[str]
    """The findings whose type is an infraction, by id."""
    material: list[str]
    """The findings of medium or high severity, by id."""


def is_material(severity: str) -> bool:
    return severity in MATERIAL_SEVERITIES


def derive_result(
    findings: Sequence[Counted], infraction_types: Collection[str], declared: Choice | None
) -> ResultOut:
    """The inspection's result. ``infraction_types`` are the codes of the taxonomy's types that
    are infractions."""
    infractions = [finding.id for finding in findings if finding.type in infraction_types]
    material = [finding.id for finding in findings if is_material(finding.severity)]
    if declared is not None:
        return ResultOut(
            code=declared.result,
            declared=True,
            reason=declared.reason,
            note=declared.note,
            infractions=infractions,
            material=material,
        )
    return ResultOut(
        code="irregularity" if infractions else "compliant",
        declared=False,
        reason=None,
        note=None,
        infractions=infractions,
        material=material,
    )
