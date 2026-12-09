"""What an inspection starts from: reasons to check, the checklist, and the proposals of signal
providers checked against the taxonomy in force."""

from __future__ import annotations

from typing import Any

from portorium.decisions.reasons import Reason, RuleReason, SignalReason, StandingReason
from portorium.inspections.opening import (
    OpenedOn,
    Versions,
    opened,
    proposals_from,
    reason_key,
)
from portorium.inspections.state import Opening
from portorium.plugins.client import PluginCall
from tests.inspection_drafts import context


def _call(plugin_id: str, *proposals: dict[str, Any], status: str = "ok") -> PluginCall:
    return PluginCall.model_validate(
        {
            "plugin_id": plugin_id,
            "plugin_version": "0.2.0",
            "status": status,
            "duration_ms": 9,
            "model_version": "m-1" if status == "ok" else None,
            "proposed_findings": list(proposals),
        }
    )


def _dropped(*calls: PluginCall) -> list[tuple[str, int, str, str | None, str]]:
    on = context()
    _, dropped = proposals_from(calls, on.snapshot, on.taxonomy)
    return [(item.plugin_id, item.index, item.type, item.field, item.reason) for item in dropped]


def test_proposals_are_numbered_in_the_order_of_the_calls_and_answers() -> None:
    on = context()
    calls = [
        _call("geo-check", {"type": "QTY.003", "confidence": 0.4}),
        _call("value-outlier", {"type": "VAL.001", "line_no": 1}, {"type": "VAL.002"}),
    ]

    proposals, dropped = proposals_from(calls, on.snapshot, on.taxonomy)

    assert [(p.id, p.plugin_id, p.type, p.status) for p in proposals] == [
        ("P1", "geo-check", "QTY.003", "proposed"),
        ("P2", "value-outlier", "VAL.001", "proposed"),
        ("P3", "value-outlier", "VAL.002", "proposed"),
    ]
    assert (proposals[0].confidence, proposals[1].line_no, proposals[1].model_version) == (
        0.4,
        1,
        "m-1",
    )
    assert dropped == []


def test_what_the_taxonomy_does_not_accept_is_dropped_and_recorded() -> None:
    call = _call(
        "value-outlier",
        {"type": "VAL.999"},
        {
            "type": "VAL.001",
            "line_no": 9,
            "prefill": {
                "found_value": 15000,
                "declared_value": "ten",
                "colour": "red",
                "line_no": 1,
            },
            "rationale": "hidden\u202etext",
        },
        {"type": "QTY.003", "prefill": {"unit": "crates", "quantity": 2.5}},
    )

    assert _dropped(call) == [
        ("value-outlier", 0, "VAL.999", None, "unknown_type"),
        ("value-outlier", 1, "VAL.001", "line_no", "no_such_line"),
        ("value-outlier", 1, "VAL.001", "declared_value", "invalid_value"),
        ("value-outlier", 1, "VAL.001", "colour", "undeclared_field"),
        ("value-outlier", 1, "VAL.001", "line_no", "undeclared_field"),
        ("value-outlier", 1, "VAL.001", "rationale", "invalid_value"),
        ("value-outlier", 2, "QTY.003", "unit", "invalid_value"),
    ]
    on = context()
    proposals, _ = proposals_from([call], on.snapshot, on.taxonomy)
    assert [(p.type, p.line_no, p.prefill, p.rationale) for p in proposals] == [
        ("VAL.001", None, {"found_value": "15000"}, ""),
        ("QTY.003", None, {"quantity": "2.5"}, ""),
    ]


def test_a_line_on_a_type_that_is_not_about_a_line_is_dropped() -> None:
    document = context().taxonomy.model_dump()
    document["types"][2]["fields"] = document["types"][2]["fields"][1:]
    document["types"][2]["correctable_from"] = []
    taxonomy = type(context().taxonomy).model_validate(document)

    _, dropped = proposals_from(
        [_call("geo-check", {"type": "QTY.003", "line_no": 1})], context().snapshot, taxonomy
    )

    assert [(item.field, item.reason) for item in dropped] == [("line_no", "not_line_level")]


def test_calls_that_failed_propose_nothing() -> None:
    failed = _call("value-outlier", status="timeout")

    assert proposals_from([failed], context().snapshot, context().taxonomy) == ([], [])


def test_a_standing_is_shown_but_not_a_reason_to_check() -> None:
    """ADR 0015: it names no condition to verify on the goods."""
    on = context()
    reasons: list[Reason] = [
        RuleReason(rule_id="R-1", version=2, title="Footwear", triggers=[]),
        StandingReason(since_version=1),
    ]

    event = opened(
        OpenedOn("decision-2", on.snapshot, "decision-2", "physical", reasons, []),
        Opening(via="next"),
        on.taxonomy,
        on.settings,
        Versions(taxonomy=3, settings=4, policy=5),
    )

    assert event.reasons == ["rule:R-1@2"]
    assert reason_key(StandingReason(since_version=1)) == "standing:1"


def test_the_opening_records_reasons_checklist_and_versions() -> None:
    on = context()
    reasons: list[Reason] = [
        RuleReason(rule_id="R-1", version=2, title="Footwear", triggers=[]),
        SignalReason(signal="ml-scorer.p_fraud", plugin_id="ml-scorer", score=0.5),
    ]

    event = opened(
        OpenedOn("decision-2", on.snapshot, "decision-1", "physical", reasons, []),
        Opening(via="direct", reason="urgent_cargo"),
        on.taxonomy,
        on.settings,
        Versions(taxonomy=3, settings=4, policy=5),
    )

    assert event.reasons == ["rule:R-1@2", "signal:ml-scorer.p_fraud"]
    assert (event.decision_id, event.controlling_decision_id) == ("decision-2", "decision-1")
    assert (event.opening.via, event.opening.reason) == ("direct", "urgent_cargo")
    assert event.checklist == ["packages", "seals"]
    assert (event.taxonomy_version, event.settings_version, event.policy_version) == (3, 4, 5)
    assert (event.declaration_id, event.office, event.control_type) == (
        "D-2026-000001",
        "NBO",
        "physical",
    )
    unconfigured = opened(
        OpenedOn("decision-1", on.snapshot, "decision-1", "drone", [], []),
        Opening(via="next"),
        on.taxonomy,
        on.settings,
        Versions(1, 1, 1),
    )
    assert unconfigured.checklist == []
