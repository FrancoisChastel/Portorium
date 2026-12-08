"""What is still wrong with a draft, and what of it blocks signing."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from portorium.inspections.checks import blockers, problems
from portorium.inspections.state import Proposal
from tests.inspection_drafts import RULE_REASON, SIGNAL_REASON, Draft, context, write

UNDERVALUED = {
    "type": "VAL.001",
    "line_no": 1,
    "fields": {"declared_value": "10000", "found_value": "15000"},
}
PROPOSAL = Proposal(
    id="P1", plugin_id="value-outlier", plugin_version="0.2.0", type="VAL.001", line_no=1
)


def _complete(draft: Draft) -> Draft:
    """Everything a draft needs to be signed, and nothing else."""
    for reason in (RULE_REASON, SIGNAL_REASON):
        write(draft, {"kind": "reason_checked", "reason": reason, "answer": "not_checked"})
    for item in ("packages", "seals"):
        write(draft, {"kind": "checklist_ticked", "item": item, "ticked": True})
    return write(draft, {"kind": "details_updated", "control_performed": "physical"})


def _codes(draft: Draft) -> list[tuple[str, list[str], str | None]]:
    found = problems(draft.state, context().snapshot, context().taxonomy, context().settings)
    return [(problem.code, problem.about, problem.field) for problem in found]


def _findings(*findings: dict[str, Any]) -> Callable[[Draft], Any]:
    return lambda draft: write(draft, {"kind": "findings_added", "findings": list(findings)})


def _commands(*commands: dict[str, Any]) -> Callable[[Draft], Any]:
    def run(draft: Draft) -> None:
        for command in commands:
            write(draft, command)

    return run


CASES: list[tuple[str, Callable[[Draft], Any], list[tuple[str, list[str], str | None]]]] = [
    ("complete", lambda draft: None, []),
    ("complete-with-a-finding", _findings(UNDERVALUED), []),
    (
        "required-field-missing",
        _findings({"type": "VAL.001", "line_no": 1, "fields": {"declared_value": "1"}}),
        [("field_missing", ["F1"], "found_value")],
    ),
    (
        "required-field-left-for-the-risk-office",
        _findings(
            {
                "type": "VAL.001",
                "line_no": 1,
                "fields": {"declared_value": "1"},
                "left_for_risk_office": ["found_value"],
            }
        ),
        [],
    ),
    (
        "required-line-missing",
        _findings({**UNDERVALUED, "line_no": None}),
        [("field_missing", ["F1"], "line_no")],
    ),
    (
        "line-not-declared",
        _findings({**UNDERVALUED, "line_no": 7}),
        [("line_unknown", ["F1"], None)],
    ),
    (
        "line-added-by-a-correction",
        _commands(
            {"kind": "correction_recorded", "path": "line.added", "line_no": 7},
            {
                "kind": "correction_resolved",
                "correction_id": "C1",
                "resolution": "confirmed",
                "type": "QTY.003",
                "fields": {"quantity": "4", "unit": "pcs"},
            },
            {"kind": "findings_added", "findings": [{**UNDERVALUED, "line_no": 7}]},
        ),
        [],
    ),
    (
        "conflict-on-one-line",
        _findings(UNDERVALUED, {**UNDERVALUED, "type": "VAL.002"}),
        [("finding_conflict", ["F1", "F2"], None)],
    ),
    (
        "no-conflict-across-lines",
        _findings(UNDERVALUED, {**UNDERVALUED, "type": "VAL.002", "line_no": 2}),
        [],
    ),
    (
        "conflict-when-a-line-is-unknown",
        _findings(
            UNDERVALUED,
            {
                **UNDERVALUED,
                "type": "VAL.002",
                "line_no": None,
                "left_for_risk_office": ["line_no"],
            },
        ),
        [("finding_conflict", ["F1", "F2"], None)],
    ),
    (
        "correction-unresolved",
        _commands(
            {
                "kind": "correction_recorded",
                "path": "line.customs_value",
                "line_no": 1,
                "found": "1",
            }
        ),
        [("correction_unresolved", ["C1"], None)],
    ),
    (
        "administrative-correction",
        _commands(
            {
                "kind": "correction_recorded",
                "path": "line.customs_value",
                "line_no": 1,
                "found": "1",
            },
            {
                "kind": "correction_resolved",
                "correction_id": "C1",
                "resolution": "administrative",
                "justification": "Typing error, checked.",
            },
        ),
        [],
    ),
    (
        "scope-not-of-the-control-performed",
        _commands(
            {"kind": "details_updated", "control_performed": "physical", "scope": "full"},
            {"kind": "details_updated", "control_performed": "documentary"},
        ),
        [("scope_invalid", [], "scope")],
    ),
]


@pytest.mark.parametrize(
    ("change", "expected"), [case[1:] for case in CASES], ids=[case[0] for case in CASES]
)
def test_problems_of_a_draft(
    change: Callable[[Draft], Any], expected: list[tuple[str, list[str], str | None]]
) -> None:
    draft = _complete(Draft.opened())

    change(draft)

    assert _codes(draft) == expected


def test_a_new_draft_lists_everything_left_to_do() -> None:
    draft = Draft.opened(proposals=[PROPOSAL])

    assert _codes(draft) == [
        ("proposal_undecided", ["P1"], None),
        ("reason_unanswered", [RULE_REASON], None),
        ("reason_unanswered", [SIGNAL_REASON], None),
        ("control_performed_missing", [], "control_performed"),
        ("checklist_unticked", ["packages"], None),
        ("checklist_unticked", ["seals"], None),
    ]


def test_unticked_checklist_items_do_not_block_signing() -> None:
    draft = Draft.opened(proposals=[PROPOSAL])
    on = context()

    blocking = blockers(draft.state, on.snapshot, on.taxonomy, on.settings)
    found = problems(draft.state, on.snapshot, on.taxonomy, on.settings)

    assert [problem.code for problem in found if problem not in blocking] == [
        "checklist_unticked",
        "checklist_unticked",
    ]
    assert all(problem.blocking for problem in blocking)
