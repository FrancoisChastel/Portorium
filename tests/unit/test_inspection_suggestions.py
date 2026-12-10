"""Text to finding inside an inspection (P9): the request the core builds, what it keeps of the
answer, and how a suggestion and the findings drafted from it fold into the draft."""

from __future__ import annotations

from typing import Any

import pytest

from portorium.canonical import digest
from portorium.decisions.reasons import Reason, RuleReason, SignalReason, StandingReason
from portorium.errors import InspectionNotOpen, InvalidRequest
from portorium.inspections.events import Paused, SuggestionRecorded
from portorium.inspections.state import SuggestedCandidate
from portorium.inspections.suggestions import checked_candidates, suggestion_request
from portorium.rules.models import Trigger
from tests.factories import declaration, line, taxonomy, taxonomy_payload
from tests.inspection_drafts import Draft, context, write

UNDERVALUED: dict[str, Any] = {
    "type": "VAL.001",
    "confidence": 0.8,
    "matched_terms": ["too cheap"],
    "prefill": {"declared_value": "10000.00", "found_value": 15000},
    "line_no": 1,
}
SNAPSHOT = declaration(line_items=[line(1), line(2, origin_country=None, quantity=None)])


def _checked(*answered: Any) -> tuple[list[SuggestedCandidate], list[dict[str, Any]]]:
    kept, dropped = checked_candidates(list(answered), SNAPSHOT, taxonomy())
    return kept, [drop.model_dump() for drop in dropped]


# --- the request -----------------------------------------------------------------------------


def test_the_request_carries_the_whole_findings_list_with_the_cores_hash() -> None:
    document = taxonomy_payload()

    body = suggestion_request("req-1", "Two cartons short", "en", (3, document), SNAPSHOT, [])

    assert body["contract_version"] == "1"
    assert (body["request_id"], body["text"], body["locale"]) == (
        "req-1",
        "Two cartons short",
        "en",
    )
    assert body["findings_list"] == {"version": 3, "sha256": digest(document), "document": document}


def test_the_request_names_lines_as_the_canonical_line_item_does() -> None:
    body = suggestion_request("req-1", "x", "fr", (1, {}), SNAPSHOT, [])

    assert body["context"]["lines"] == [
        {
            "line_no": 1,
            "hs_code": "64039900",
            "description": "Leather footwear",
            "customs_value": "10000",
            "gross_weight_kg": "500",
            "origin_country": "VN",
            "quantity": "1000",
            "unit": "pair",
        },
        {
            "line_no": 2,
            "hs_code": "64039900",
            "description": "Leather footwear",
            "customs_value": "10000",
            "gross_weight_kg": "500",
            "unit": "pair",
        },
    ]


def test_the_request_leaves_out_a_standing_which_names_nothing_to_find() -> None:
    """The plugin contract knows rule and signal reasons only (ADR 0015)."""
    reasons: list[Reason] = [
        StandingReason(since_version=1),
        SignalReason(signal="ml-scorer.p_fraud", plugin_id="ml-scorer", score=0.91),
    ]

    body = suggestion_request("req-1", "x", "en", (1, {}), SNAPSHOT, reasons)

    assert body["context"]["reasons"] == [{"kind": "signal", "signal": "ml-scorer.p_fraud"}]


def test_the_request_gives_each_reason_its_kind_and_title_or_signal_only() -> None:
    reasons: list[Reason] = [
        RuleReason(
            rule_id="R-1",
            version=2,
            title="Footwear, chapter 64",
            triggers=[Trigger(field="hs.chapter", op="equals", expected="64", actual="64")],
        ),
        SignalReason(signal="ml-scorer.p_fraud", plugin_id="ml-scorer", score=0.91),
    ]

    body = suggestion_request("req-1", "x", "en", (1, {}), SNAPSHOT, reasons)

    assert body["context"]["reasons"] == [
        {"kind": "rule", "title": "Footwear, chapter 64"},
        {"kind": "signal", "signal": "ml-scorer.p_fraud"},
    ]
    assert set(body) == {
        "contract_version",
        "request_id",
        "text",
        "locale",
        "findings_list",
        "context",
    }
    assert set(body["context"]) == {"lines", "reasons"}


# --- what is kept of the answer --------------------------------------------------------------


def test_a_candidate_that_fits_is_kept_with_canonical_values() -> None:
    kept, dropped = _checked(UNDERVALUED)

    assert dropped == []
    assert [candidate.model_dump() for candidate in kept] == [
        {
            "type": "VAL.001",
            "confidence": 0.8,
            "matched_terms": ["too cheap"],
            "prefill": {"declared_value": "10000", "found_value": "15000"},
            "line_no": 1,
        }
    ]


def test_a_candidate_of_a_type_the_findings_list_does_not_have_is_dropped() -> None:
    kept, dropped = _checked({"type": "XYZ.999", "confidence": 0.9}, UNDERVALUED)

    assert [candidate.type for candidate in kept] == ["VAL.001"]
    assert dropped == [{"index": 0, "type": "XYZ.999", "field": None, "reason": "unknown_type"}]


@pytest.mark.parametrize(
    ("candidate", "named"),
    [
        (UNDERVALUED | {"confidence": 1.2}, "VAL.001"),
        (UNDERVALUED | {"confidence": -0.1}, "VAL.001"),
        ({k: v for k, v in UNDERVALUED.items() if k != "confidence"}, "VAL.001"),
        (UNDERVALUED | {"prefill": {"declared_value": True}}, "VAL.001"),
        (UNDERVALUED | {"line_no": "1"}, "VAL.001"),
        ({"confidence": 0.5}, None),
        ({"type": "a type with spaces", "confidence": 0.5}, None),
        ("VAL.001", None),
    ],
    ids=[
        "confidence-above-one",
        "confidence-below-zero",
        "no-confidence",
        "boolean-prefill",
        "line-as-text",
        "no-type",
        "unprintable-type",
        "not-an-object",
    ],
)
def test_a_candidate_without_the_contracts_shape_is_dropped(candidate: Any, named: Any) -> None:
    kept, dropped = _checked(candidate, UNDERVALUED)

    assert len(kept) == 1
    assert dropped == [{"index": 0, "type": named, "field": None, "reason": "invalid_candidate"}]


def test_a_confidence_of_minus_zero_is_read_as_zero() -> None:
    (kept,), _ = _checked(UNDERVALUED | {"confidence": -0.0})

    assert str(kept.confidence) == "0.0"


@pytest.mark.parametrize(
    ("change", "field", "reason"),
    [
        ({"prefill": {"declared_value": "10000", "colour": "red"}}, "colour", "undeclared_field"),
        ({"prefill": {"declared_value": "-5"}}, "declared_value", "invalid_value"),
        ({"prefill": {"declared_value": "1E+999999999"}}, "declared_value", "invalid_value"),
        ({"prefill": {"line_no": 1}}, "line_no", "undeclared_field"),
        ({"line_no": 7}, "line_no", "no_such_line"),
        ({"matched_terms": ["ok", "bad\u202eterm"]}, "matched_terms", "invalid_value"),
        ({"matched_terms": ["ok", "t" * 201]}, "matched_terms", "invalid_value"),
    ],
    ids=[
        "undeclared-field",
        "negative-amount",
        "huge-number",
        "line-in-prefill",
        "no-such-line",
        "bidi-term",
        "term-too-long",
    ],
)
def test_what_does_not_fit_is_dropped_and_the_candidate_kept(
    change: dict[str, Any], field: str, reason: str
) -> None:
    (kept,), dropped = _checked(UNDERVALUED | change)

    assert kept.type == "VAL.001"
    assert dropped == [{"index": 0, "type": "VAL.001", "field": field, "reason": reason}]
    assert field not in kept.prefill


def test_a_candidate_with_more_than_twenty_terms_keeps_the_first_twenty() -> None:
    terms = [f"term {n}" for n in range(25)]

    (kept,), dropped = _checked(UNDERVALUED | {"matched_terms": terms})

    assert kept.matched_terms == terms[:20]
    assert (kept.prefill, kept.line_no) == ({"declared_value": "10000", "found_value": "15000"}, 1)
    assert dropped == [
        {"index": 0, "type": "VAL.001", "field": "matched_terms", "reason": "invalid_value"}
    ]


def test_a_line_on_a_type_that_is_not_about_one_is_dropped() -> None:
    about_nothing = taxonomy_payload()["types"][0] | {
        "code": "VAL.009",
        "fields": [],
        "summary": {"en": "x", "fr": "x"},
        "conflicts": [],
        "correctable_from": [],
    }
    findings = taxonomy(types=[about_nothing])

    (kept,), dropped = checked_candidates(
        [{"type": "VAL.009", "confidence": 0.4, "line_no": 1}], SNAPSHOT, findings
    )

    assert kept.line_no is None
    assert [drop.model_dump() for drop in dropped] == [
        {"index": 0, "type": "VAL.009", "field": "line_no", "reason": "not_line_level"}
    ]


# --- the fold --------------------------------------------------------------------------------


def _recorded(suggestion_id: str = "S1", **overrides: Any) -> SuggestionRecorded:
    base: dict[str, Any] = {
        "suggestion_id": suggestion_id,
        "text": "Line 1 looks too cheap: 15000 found.",
        "locale": "en",
        "plugin_id": "text-to-finding",
        "plugin_version": "0.1.0",
        "source": "heuristic",
        "model_version": "heuristic-2",
        "fallback_reason": "no_model_configured",
        "status": "ok",
        "duration_ms": 41,
        "candidates": [
            {
                "type": "VAL.001",
                "confidence": 0.8,
                "matched_terms": ["too cheap"],
                "prefill": {"found_value": "15000"},
                "line_no": 1,
            },
            {"type": "QTY.003", "confidence": 0.3},
        ],
        "dropped": [],
    }
    return SuggestionRecorded.model_validate(base | overrides)


ELSEWHERE = {"suggestion_id": "S9", "candidate": 0}


def _use(candidate: int = 0, **finding: Any) -> dict[str, Any]:
    item = {"type": "VAL.001", "suggestion": {"suggestion_id": "S1", "candidate": candidate}}
    return {"kind": "findings_added", "findings": [item | finding]}


def test_a_suggestion_is_kept_in_the_draft_under_the_next_number() -> None:
    draft = Draft.opened().add(_recorded()).add(_recorded("S2", status="timeout", candidates=[]))

    suggestions = draft.state.suggestions

    assert [(item.id, item.status) for item in suggestions] == [("S1", "ok"), ("S2", "timeout")]
    assert suggestions[0].text == "Line 1 looks too cheap: 15000 found."


@pytest.mark.parametrize("suggestion_id", ["S2", "S0", "P1"])
def test_a_suggestion_number_is_never_skipped_or_reused(suggestion_id: str) -> None:
    with pytest.raises(InvalidRequest, match="The next suggestion of this inspection is S1"):
        Draft.opened().add(_recorded(suggestion_id))


def test_a_suggestion_is_recorded_only_while_the_inspection_is_open() -> None:
    with pytest.raises(InspectionNotOpen):
        Draft.opened().add(Paused()).add(_recorded())


def test_using_a_candidate_drafts_a_finding_with_its_prefill_locked() -> None:
    draft = Draft.opened().add(_recorded())

    write(draft, _use(fields={"declared_value": "10000"}))

    (finding,) = draft.state.findings
    assert finding.provenance.model_dump() == {
        "source": "text_to_finding",
        "suggestion_id": "S1",
        "candidate": 0,
    }
    assert (finding.decision, finding.line_no) == ("confirmed", 1)
    assert finding.fields == {"found_value": "15000", "declared_value": "10000"}
    assert finding.locked == ["line_no", "found_value"]


def test_the_prefill_of_a_candidate_cannot_be_changed_afterwards() -> None:
    draft = Draft.opened().add(_recorded())
    write(draft, _use())

    update = {"kind": "finding_updated", "finding_id": "F1", "fields": {"found_value": "1"}}

    with pytest.raises(InvalidRequest, match="filled in from the finding's source"):
        write(draft, update)


@pytest.mark.parametrize(
    ("command", "message"),
    [
        (_use(candidate=3), "no candidate 3 of suggestion S1"),
        (_use() | {"findings": [{"type": "VAL.001", "suggestion": ELSEWHERE}]}, "suggestion S9"),
        (_use(type="QTY.003"), "That candidate proposed VAL.001"),
    ],
    ids=["no-such-candidate", "no-such-suggestion", "other-type"],
)
def test_a_finding_must_use_a_candidate_the_inspection_holds_as_it_was_proposed(
    command: dict[str, Any], message: str
) -> None:
    draft = Draft.opened().add(_recorded())

    with pytest.raises(InvalidRequest, match=message):
        write(draft, command)


def test_a_candidate_is_used_by_one_finding_at_a_time() -> None:
    draft = Draft.opened().add(_recorded())
    write(draft, _use())

    with pytest.raises(InvalidRequest, match="already a finding"):
        write(draft, _use())
    write(draft, {"kind": "finding_removed", "finding_id": "F1"})
    write(draft, _use())

    assert [finding.id for finding in draft.state.findings] == ["F2"]


def test_the_reducer_refuses_a_finding_naming_a_candidate_it_does_not_hold() -> None:
    draft = Draft.opened().add(_recorded())
    write(draft, _use())
    forged = draft.events[-1].payload.model_copy()
    finding = forged.findings[0]  # type: ignore[union-attr]
    elsewhere = finding.model_copy(
        update={"id": "F2", "provenance": finding.provenance.model_copy(update={"candidate": 5})}
    )

    with pytest.raises(InvalidRequest, match="no candidate 5 of suggestion S1"):
        draft.add(forged.model_copy(update={"findings": [elsewhere]}))


def test_a_suggestion_never_changes_what_else_the_draft_holds() -> None:
    before = Draft.opened().state
    after = Draft.opened().add(_recorded()).state

    unchanged = {"findings", "proposals", "corrections", "reason_checks", "findings_made"}
    assert {name: getattr(after, name) for name in unchanged} == {
        name: getattr(before, name) for name in unchanged
    }
    assert context().snapshot.line_items[0].line_no == 1
