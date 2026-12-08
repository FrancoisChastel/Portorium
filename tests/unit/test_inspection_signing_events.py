"""The events P2-ii adds to an inspection's chain: the declared outcome, signing, and the first
event of a revision."""

from __future__ import annotations

import dataclasses
from datetime import timedelta
from typing import Any

import pytest
from pydantic import ValidationError

from portorium.errors import InspectionNotOpen, InvalidRequest, NotOwner
from portorium.inspections.checks import blockers
from portorium.inspections.clock import active_time
from portorium.inspections.commands import Context
from portorium.inspections.events import OpenedAsRevision, Paused, Signed
from portorium.inspections.state import Revises
from portorium.outcomes.taxonomy import TaxonomyDocument
from portorium.reports.frozen import DRAFT_FIELDS
from tests.factories import finding_field, finding_type, taxonomy_payload, text
from tests.inspection_drafts import (
    OTHER_OFFICER,
    RULE_REASON,
    SIGNAL_REASON,
    T0,
    Draft,
    context,
    opened,
    write,
)
from tests.report_inputs import UNDERVALUED, complete

NOT_PERFORMED = {"result": "not_performed", "reason": "goods_unavailable", "note": "Gone."}


def _codes(draft: Draft) -> list[str]:
    on = context()
    return [p.code for p in blockers(draft.state, on.snapshot, on.taxonomy, on.settings)]


def test_the_officer_declares_an_outcome_and_can_withdraw_it() -> None:
    draft = complete(Draft.opened())

    write(draft, {"kind": "outcome_declared", "outcome": NOT_PERFORMED})
    declared = draft.state.outcome
    write(draft, {"kind": "outcome_declared", "outcome": None})

    assert declared is not None
    assert (declared.result, declared.reason) == ("not_performed", "goods_unavailable")
    assert draft.state.outcome is None


@pytest.mark.parametrize(
    "outcome",
    [
        {"result": "inconclusive", "reason": "goods_unavailable", "note": "x"},
        {"result": "not_performed", "reason": "analysis_inconclusive", "note": "x"},
        {"result": "compliant", "reason": "other", "note": "x"},
        {"result": "inconclusive", "reason": "other"},
    ],
    ids=["reason-of-another-result", "reason-of-inconclusive", "not-a-choice", "no-note"],
)
def test_a_declared_outcome_needs_a_reason_of_its_result_and_a_note(
    outcome: dict[str, Any],
) -> None:
    with pytest.raises(ValidationError):
        write(Draft.opened(), {"kind": "outcome_declared", "outcome": outcome})


def _not_performed_draft() -> Draft:
    """Reasons not checked, nothing ticked, the control performed given: nothing else blocks."""
    draft = Draft.opened()
    for reason in (RULE_REASON, SIGNAL_REASON):
        write(draft, {"kind": "reason_checked", "reason": reason, "answer": "not_checked"})
    write(draft, {"kind": "details_updated", "control_performed": "none"})
    return write(draft, {"kind": "outcome_declared", "outcome": NOT_PERFORMED})


def _problem(draft: Draft, code: str) -> list[str]:
    on = context()
    found = blockers(draft.state, on.snapshot, on.taxonomy, on.settings)
    return next((problem.about for problem in found if problem.code == code), [])


EVIDENCE: list[tuple[str, list[dict[str, Any]], list[str]]] = [
    ("a-finding", [{"kind": "findings_added", "findings": [UNDERVALUED]}], ["F1"]),
    (
        "an-administrative-correction",
        [
            {
                "kind": "correction_recorded",
                "path": "line.customs_value",
                "line_no": 1,
                "found": "2",
            },
            {
                "kind": "correction_resolved",
                "correction_id": "C1",
                "resolution": "administrative",
                "justification": "Keyed in wrongly by the broker.",
            },
        ],
        ["C1"],
    ),
    (
        "a-confirmed-reason",
        [{"kind": "reason_checked", "reason": RULE_REASON, "answer": "confirmed"}],
        [RULE_REASON],
    ),
    (
        "a-reason-not-confirmed",
        [{"kind": "reason_checked", "reason": SIGNAL_REASON, "answer": "not_confirmed"}],
        [SIGNAL_REASON],
    ),
    ("a-ticked-item", [{"kind": "checklist_ticked", "item": "seals", "ticked": True}], ["seals"]),
]


def test_an_inspection_not_performed_with_nothing_found_or_checked_signs() -> None:
    assert _codes(_not_performed_draft()) == []


@pytest.mark.parametrize(
    ("events", "about"), [case[1:] for case in EVIDENCE], ids=[case[0] for case in EVIDENCE]
)
def test_an_inspection_not_performed_carries_no_evidence(
    events: list[dict[str, Any]], about: list[str]
) -> None:
    draft = _not_performed_draft()
    for event in events:
        write(draft, event)

    assert _codes(draft) == ["not_performed_with_evidence"]
    assert _problem(draft, "not_performed_with_evidence") == about


def _with_observation_type() -> Context:
    """The test taxonomy, and a finding type that is not an infraction."""
    payload = taxonomy_payload()
    observed = finding_type(
        "QTY.009",
        infraction=False,
        severity="low",
        fields=[finding_field()],
        summary=text("{comment}", "{comment}"),
        correctable_from=[],
        conflicts=[],
    )
    return dataclasses.replace(
        context(),
        taxonomy=TaxonomyDocument.model_validate(
            payload | {"types": [*payload["types"], observed]}
        ),
    )


def test_a_declared_inconclusive_cannot_hide_an_infraction() -> None:
    on = _with_observation_type()
    draft = complete(Draft.opened())
    inconclusive = {"result": "inconclusive", "reason": "insufficient_evidence", "note": "Unsure."}
    write(draft, {"kind": "outcome_declared", "outcome": inconclusive}, on)
    write(
        draft,
        {"kind": "findings_added", "findings": [{"type": "QTY.009", "fields": {"comment": "x"}}]},
        on,
    )
    kept = [p.code for p in blockers(draft.state, on.snapshot, on.taxonomy, on.settings)]
    write(draft, {"kind": "findings_added", "findings": [UNDERVALUED]}, on)

    found = blockers(draft.state, on.snapshot, on.taxonomy, on.settings)

    assert kept == []
    assert [(p.code, p.about) for p in found] == [("inconclusive_with_infraction", ["F2"])]


def test_signing_closes_the_draft_stops_its_clock_and_names_the_report() -> None:
    draft = complete(Draft.opened())

    draft.add(Signed(report_id="R-1", revision=1), minutes=30)
    state = draft.state

    assert (state.status, state.report_id, state.clock[-1].kind) == ("signed", "R-1", "signed")
    assert active_time(state.clock, T0 + timedelta(hours=5)) == timedelta(minutes=30)


@pytest.mark.parametrize(
    ("before", "actor", "refused"),
    [
        (Paused(), "officer-flo", InspectionNotOpen),
        (None, OTHER_OFFICER, NotOwner),
    ],
    ids=["paused", "not-the-owner"],
)
def test_only_the_owner_signs_and_only_an_open_inspection(
    before: Paused | None, actor: str, refused: type[Exception]
) -> None:
    draft = Draft.opened()
    if before is not None:
        draft.add(before)

    with pytest.raises(refused):
        draft.add(Signed(report_id="R-1", revision=1), actor=actor)


def test_a_signed_draft_takes_nothing_more_and_names_its_own_revision() -> None:
    with pytest.raises(InvalidRequest):
        Draft.opened().add(Signed(report_id="R-1", revision=2))
    draft = Draft.opened().add(Signed(report_id="R-1", revision=1))

    with pytest.raises(InspectionNotOpen):
        draft.add(Paused())


def _revision(draft: Draft, **overrides: Any) -> OpenedAsRevision:
    state = draft.state
    seeded = state.model_dump(include=set(DRAFT_FIELDS))
    base: dict[str, Any] = {
        **opened().model_dump(exclude={"kind", "reasons", "checklist", "proposals", "dropped"}),
        "revision": 2,
        "revises": Revises(report_id="R-1", report_sha256="a" * 64, reason="Lab result."),
        "draft": seeded,
    }
    return OpenedAsRevision.model_validate(base | overrides)


def test_a_revision_starts_open_from_the_draft_it_corrects() -> None:
    signed = complete(Draft.opened())
    write(signed, {"kind": "findings_added", "findings": [UNDERVALUED]})

    revision = Draft(inspection_id="I-2").add(_revision(signed), actor=OTHER_OFFICER)
    write(
        revision,
        {"kind": "findings_added", "findings": [UNDERVALUED | {"line_no": 2}]},
        actor=OTHER_OFFICER,
    )
    state = revision.state

    assert (state.status, state.owner, state.revision) == ("open", OTHER_OFFICER, 2)
    assert state.revises is not None
    assert state.revises.report_id == "R-1"
    assert [finding.id for finding in state.findings] == ["F1", "F2"]
    assert state.details == signed.state.details
    assert state.clock[0].kind == "opened"


def test_a_revision_is_at_least_the_second_and_only_ever_a_first_event() -> None:
    with pytest.raises(ValidationError):
        _revision(Draft.opened(), revision=1)

    with pytest.raises(InvalidRequest):
        Draft.opened().add(_revision(Draft.opened()))
