"""What the server makes of what an officer sends, and what it refuses."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from portorium.errors import InvalidRequest
from portorium.inspections.state import CorrectionSource, OfficerSource
from tests.inspection_drafts import COMMANDS, Draft, context, write

UNDERVALUATION = {"kind": "correction_recorded", "path": "line.customs_value", "line_no": 1}


def _corrected(**command: Any) -> Draft:
    return write(Draft.opened(), UNDERVALUATION | {"found": "15000"} | command)


def test_a_correction_reads_its_declared_value_and_ranks_its_candidates() -> None:
    (correction,) = _corrected().state.corrections

    assert (correction.id, correction.declared, correction.found) == ("C1", "10000", "15000")
    assert [(item.type, item.rank, item.line_no) for item in correction.candidates] == [
        ("VAL.001", 1, 1)
    ]
    assert correction.resolution is None


def test_confirming_a_candidate_makes_a_finding_locked_to_the_correction() -> None:
    draft = _corrected()

    write(
        draft,
        {
            "kind": "correction_resolved",
            "correction_id": "C1",
            "resolution": "confirmed",
            "type": "VAL.001",
            "fields": {"comment": "Invoice found in the cab."},
            "severity": "medium",
        },
    )

    (finding,) = draft.state.findings
    assert finding.model_dump() == {
        "id": "F1",
        "type": "VAL.001",
        "line_no": 1,
        "fields": {
            "declared_value": "10000",
            "found_value": "15000",
            "comment": "Invoice found in the cab.",
        },
        "left_for_risk_office": [],
        "severity": "medium",
        "locked": ["line_no", "declared_value", "found_value"],
        "provenance": {"source": "correction", "correction_id": "C1"},
        "decision": "confirmed",
    }
    assert draft.state.corrections[0].resolution is not None


def test_picking_another_type_keeps_only_the_corrected_line() -> None:
    draft = _corrected()

    write(
        draft,
        {
            "kind": "correction_resolved",
            "correction_id": "C1",
            "resolution": "other_type",
            "type": "QTY.003",
            "fields": {"quantity": "3", "unit": "pcs"},
        },
    )

    (finding,) = draft.state.findings
    assert (finding.type, finding.line_no, finding.locked, finding.decision) == (
        "QTY.003",
        1,
        ["line_no"],
        "other_type",
    )
    assert finding.provenance == CorrectionSource(correction_id="C1")


def test_an_administrative_correction_is_kept_and_flagged_without_a_finding() -> None:
    draft = _corrected()

    write(
        draft,
        {
            "kind": "correction_resolved",
            "correction_id": "C1",
            "resolution": "administrative",
            "justification": "  Keying error, invoice matches.  ",
        },
    )

    resolution = draft.state.corrections[0].resolution
    assert resolution is not None
    assert (resolution.kind, resolution.justification, resolution.finding_id) == (
        "administrative",
        "Keying error, invoice matches.",
        None,
    )
    assert draft.state.findings == []


RESOLUTIONS_REFUSED = [
    ({"resolution": "confirmed", "type": "VAL.002"}, "does not propose"),
    ({"resolution": "confirmed"}, "which finding type"),
    ({"resolution": "other_type", "type": "VAL.001"}, "confirm it instead"),
    ({"resolution": "administrative"}, "justification"),
    (
        {"resolution": "administrative", "type": "VAL.001", "justification": "Long enough."},
        "no finding",
    ),
    (
        {"resolution": "confirmed", "type": "VAL.001", "justification": "Long enough."},
        "Only an administrative",
    ),
    (
        {"resolution": "confirmed", "type": "VAL.001", "fields": {"found_value": "16000"}},
        "filled in from the finding's source",
    ),
    ({"resolution": "confirmed", "type": "VAL.001", "line_no": 2}, "extra"),
    ({"correction_id": "C9", "resolution": "administrative", "justification": "x" * 12}, "C9"),
]


@pytest.mark.parametrize(
    ("command", "message"), RESOLUTIONS_REFUSED, ids=[m for _, m in RESOLUTIONS_REFUSED]
)
def test_a_resolution_that_does_not_fit_is_refused(command: dict[str, Any], message: str) -> None:
    draft = _corrected()
    resolution = {"kind": "correction_resolved", "correction_id": "C1"} | command

    with pytest.raises((InvalidRequest, ValidationError), match=message):
        write(draft, resolution)


@pytest.mark.parametrize("justification", ["too short", " " * 12, "\u200b" * 12])
def test_an_administrative_justification_needs_ten_visible_characters(justification: str) -> None:
    command = {
        "kind": "correction_resolved",
        "correction_id": "C1",
        "resolution": "administrative",
        "justification": justification,
    }

    with pytest.raises(ValidationError):
        COMMANDS.validate_python(command)


def test_removing_a_line_needs_a_justification_and_only_it_takes_one() -> None:
    removal = {"kind": "correction_recorded", "path": "line.removed", "line_no": 2}

    with pytest.raises(InvalidRequest, match="justification"):
        write(Draft.opened(), removal)
    with pytest.raises(InvalidRequest, match="Only the removal"):
        _corrected(justification="Because I said so.")
    draft = write(Draft.opened(), removal | {"justification": "Not on the truck at all."})
    correction = draft.state.corrections[0]
    assert (correction.justification, correction.candidates) == ("Not on the truck at all.", [])


def test_adding_a_line_proposes_undeclared_goods() -> None:
    draft = write(
        Draft.opened(), {"kind": "correction_recorded", "path": "line.added", "line_no": 3}
    )

    candidate = draft.state.corrections[0].candidates[0]
    assert (candidate.type, candidate.line_no, candidate.prefill) == ("QTY.003", 3, {})


FINDINGS_REFUSED = [
    ({"type": "XYZ.001"}, "no type XYZ.001"),
    ({"type": "VAL.001", "fields": {"colour": "red"}}, "no field 'colour'"),
    ({"type": "VAL.001", "fields": {"line_no": 1}}, "no field 'line_no'"),
    ({"type": "VAL.001", "fields": {"found_value": "lots"}}, "must be a number"),
    ({"type": "VAL.001", "fields": {"found_value": "-1"}}, "must not be negative"),
    ({"type": "VAL.001", "fields": {"found_value": "1.23456"}}, "4 decimals"),
    ({"type": "VAL.001", "fields": {"found_value": True}}, "valid string"),
    ({"type": "VAL.001", "fields": {"comment": "a\u202eb"}}, "visible text"),
    ({"type": "QTY.003", "fields": {"unit": "crates"}}, "options"),
    ({"type": "VAL.001", "left_for_risk_office": ["colour"]}, "no field 'colour' to leave"),
    (
        {
            "type": "VAL.001",
            "fields": {"found_value": "1"},
            "left_for_risk_office": ["found_value"],
        },
        "cannot be left",
    ),
    ({"type": "VAL.001", "line_no": 1, "left_for_risk_office": ["line_no"]}, "cannot be left"),
]


@pytest.mark.parametrize(
    ("finding", "message"), FINDINGS_REFUSED, ids=[m for _, m in FINDINGS_REFUSED]
)
def test_a_finding_that_does_not_fit_its_type_is_refused(
    finding: dict[str, Any], message: str
) -> None:
    with pytest.raises((InvalidRequest, ValidationError), match=message):
        write(Draft.opened(), {"kind": "findings_added", "findings": [finding]})


def test_a_type_that_is_not_line_level_takes_no_line() -> None:
    plain = {"type": "VAL.001", "line_no": 1}
    document = context().taxonomy.model_dump()
    document["types"][2]["fields"] = document["types"][2]["fields"][1:]
    document["types"][2]["correctable_from"] = []
    on = context()
    on = type(on)(on.snapshot, type(on.taxonomy).model_validate(document), on.settings, on.policy)

    with pytest.raises(InvalidRequest, match="not about a line"):
        write(
            Draft.opened(),
            {"kind": "findings_added", "findings": [plain | {"type": "QTY.003"}]},
            on,
        )
    write(Draft.opened(), {"kind": "findings_added", "findings": [plain]}, on)


def test_findings_are_added_in_bulk_with_the_officer_as_their_source() -> None:
    draft = write(
        Draft.opened(),
        {
            "kind": "findings_added",
            "findings": [
                {"type": "VAL.001", "line_no": 1, "fields": {"found_value": "15000.5"}},
                {"type": "QTY.003", "fields": {"quantity": 12, "unit": "kg"}, "severity": "low"},
            ],
        },
    )

    findings = draft.state.findings
    assert [(f.id, f.type, f.severity, f.decision) for f in findings] == [
        ("F1", "VAL.001", "high", "added"),
        ("F2", "QTY.003", "low", "added"),
    ]
    assert findings[1].fields == {"quantity": "12", "unit": "kg"}
    assert all(finding.provenance == OfficerSource() for finding in findings)
    assert findings[0].locked == []


def test_updating_a_finding_replaces_what_the_officer_gave_and_keeps_what_is_locked() -> None:
    draft = _corrected()
    write(
        draft,
        {
            "kind": "correction_resolved",
            "correction_id": "C1",
            "resolution": "confirmed",
            "type": "VAL.001",
            "fields": {"comment": "first"},
        },
    )

    write(
        draft,
        {
            "kind": "finding_updated",
            "finding_id": "F1",
            "fields": {},
            "left_for_risk_office": ["comment"],
            "severity": "low",
        },
    )

    (finding,) = draft.state.findings
    assert (finding.fields, finding.left_for_risk_office, finding.severity) == (
        {"declared_value": "10000", "found_value": "15000"},
        ["comment"],
        "low",
    )
    with pytest.raises(InvalidRequest, match="filled in from"):
        write(
            draft,
            {"kind": "finding_updated", "finding_id": "F1", "fields": {"declared_value": "9"}},
        )
    with pytest.raises(InvalidRequest, match="line_no was filled in"):
        write(draft, {"kind": "finding_updated", "finding_id": "F1", "line_no": 2})
    with pytest.raises(InvalidRequest, match="no finding F7"):
        write(draft, {"kind": "finding_updated", "finding_id": "F7"})


DETAILS_REFUSED = [
    ({"control_performed": "drone"}, "not a control type"),
    ({"scope": "full"}, "not a scope"),
    ({"control_performed": "documentary", "scope": "full"}, "not a scope"),
    ({"documents_checked": [0, 2]}, "2 document"),
    ({"documents_checked": [1, 1]}, "checked once"),
    ({"declarant_acknowledged": True}, "only when the declarant was present"),
    ({"declarant_present": False, "declarant_acknowledged": False}, "only when"),
    ({"intelligence": {"category": "gossip", "note": "x"}}, "not an intelligence category"),
    ({}, "at least one detail"),
]


@pytest.mark.parametrize(
    ("details", "message"), DETAILS_REFUSED, ids=[m for _, m in DETAILS_REFUSED]
)
def test_details_that_do_not_fit_the_inspection_are_refused(
    details: dict[str, Any], message: str
) -> None:
    with pytest.raises(InvalidRequest, match=message):
        write(Draft.opened(), {"kind": "details_updated"} | details)


def test_every_detail_is_recorded() -> None:
    details = {
        "control_performed": "physical",
        "scope": "partial",
        "scan": {"result": "anomaly", "note": "Dense mass behind the pallets."},
        "declarant_present": True,
        "declarant_acknowledged": True,
        "seals_broken": ["SL-0001"],
        "seals_applied": ["SL-0002", "SL-0003"],
        "samples": [{"reference": "LAB-77", "description": "Two pairs."}],
        "documents_checked": [1, 0],
        "observations": "Container clean.\nPallets intact.",
        "intelligence": {"category": "smuggling_route", "note": "False floor seen before."},
    }

    draft = write(Draft.opened(), {"kind": "details_updated"} | details)

    assert draft.state.details.model_dump(mode="json") == details


@pytest.mark.parametrize(
    "command",
    [
        {"kind": "opened"},
        {"kind": "paused"},
        {"kind": "taken_over", "reason": "x"},
        {"kind": "time_note_added", "note": "x", "at": "2026-06-15T10:00:00Z"},
        {"kind": "correction_recorded", "path": "line.customs_value", "declared": "1"},
        {"kind": "reason_checked", "reason": "rule:R-1@1"},
    ],
    ids=["opened", "paused", "taken-over", "time-given", "declared-given", "no-answer"],
)
def test_a_client_cannot_send_lifecycle_events_times_or_declared_values(
    command: dict[str, Any],
) -> None:
    with pytest.raises(ValidationError):
        COMMANDS.validate_python(command)


def test_without_intelligence_categories_no_intelligence_signal_is_recorded() -> None:
    from tests.factories import settings as settings_document
    from tests.inspection_drafts import context

    on = context()
    bare = type(on)(
        on.snapshot, on.taxonomy, settings_document(intelligence_categories=[]), on.policy
    )
    signal = {"kind": "details_updated", "intelligence": {"category": "other", "note": "x"}}

    with pytest.raises(InvalidRequest, match="not an intelligence category"):
        write(Draft.opened(), signal, bare)
    write(Draft.opened(), {"kind": "details_updated", "intelligence": None}, bare)
