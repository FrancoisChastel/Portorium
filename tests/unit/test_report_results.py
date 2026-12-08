"""The result follows from the accepted findings, unless the officer declares it."""

from __future__ import annotations

import pytest

from portorium.reports.results import Choice, Counted, ResultOut, derive_result, is_material

INFRACTIONS = {"VAL.001", "QTY.003"}
UNDERVALUED = Counted("F1", "VAL.001", "high")
COMPLIANT_NOTE = Counted("F2", "COMP.001", "none")
BEHAVIOUR = Counted("F3", "BEH.002", "medium")
UNDECLARED_MINOR = Counted("F4", "QTY.003", "low")

CASES: list[tuple[str, list[Counted], Choice | None, tuple[str, bool, list[str], list[str]]]] = [
    ("no-finding", [], None, ("compliant", False, [], [])),
    (
        "only-findings-that-are-not-infractions",
        [COMPLIANT_NOTE],
        None,
        ("compliant", False, [], []),
    ),
    (
        "a-material-observation-is-not-an-irregularity",
        [BEHAVIOUR],
        None,
        ("compliant", False, [], ["F3"]),
    ),
    ("one-infraction", [UNDERVALUED], None, ("irregularity", False, ["F1"], ["F1"])),
    (
        "a-minor-infraction-is-still-an-irregularity",
        [UNDECLARED_MINOR, COMPLIANT_NOTE],
        None,
        ("irregularity", False, ["F4"], []),
    ),
    (
        "infractions-and-observations",
        [UNDERVALUED, BEHAVIOUR, UNDECLARED_MINOR],
        None,
        ("irregularity", False, ["F1", "F4"], ["F1", "F3"]),
    ),
    (
        "declared-inconclusive-keeps-its-findings",
        [UNDERVALUED],
        Choice("inconclusive", "analysis_inconclusive", "The laboratory could not say."),
        ("inconclusive", True, ["F1"], ["F1"]),
    ),
    (
        "declared-not-performed",
        [],
        Choice("not_performed", "goods_unavailable", "The container had left."),
        ("not_performed", True, [], []),
    ),
]


@pytest.mark.parametrize(
    ("findings", "declared", "expected"),
    [case[1:] for case in CASES],
    ids=[case[0] for case in CASES],
)
def test_result(
    findings: list[Counted],
    declared: Choice | None,
    expected: tuple[str, bool, list[str], list[str]],
) -> None:
    result = derive_result(findings, INFRACTIONS, declared)

    assert (result.code, result.declared, result.infractions, result.material) == expected


def test_a_declared_result_carries_its_reason_and_note_and_a_derived_one_none() -> None:
    choice = Choice("inconclusive", "insufficient_evidence", "Seals were intact.")

    declared = derive_result([], INFRACTIONS, choice)
    derived = derive_result([], INFRACTIONS, None)

    assert (declared.reason, declared.note) == ("insufficient_evidence", "Seals were intact.")
    assert (derived.reason, derived.note) == (None, None)
    assert isinstance(derived, ResultOut)


@pytest.mark.parametrize(
    ("severity", "material"),
    [("none", False), ("low", False), ("medium", True), ("high", True)],
)
def test_material_means_medium_or_high(severity: str, material: bool) -> None:
    assert is_material(severity) is material
