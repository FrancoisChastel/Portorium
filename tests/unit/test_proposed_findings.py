"""Signal providers may propose findings with their answer (contract v1, additive).

The proposals are kept in the plugin-call record, outside the decision result, so replay is
unaffected. A record without proposals is stored exactly as before, and records stored before
proposals existed read as having none.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from portorium.plugins.client import PluginCall, fetch_signals
from portorium.plugins.contract import PluginManifest, ProposedFinding
from tests.factories import declaration
from tests.support import manifest_payload

PROPOSAL: dict[str, Any] = {
    "type": "VAL.001",
    "prefill": {"declared_value": "10000", "found_value": 15000},
    "line_no": 1,
    "confidence": 0.8,
    "rationale": "The value per kilogram is far below the reference.",
}


def _answer(**extra: Any) -> dict[str, Any]:
    return {"model_version": "m-1", "signals": [{"name": "p_fraud", "score": 0.5}], **extra}


def _signals_and_call(body: Any) -> tuple[dict[str, float], PluginCall]:
    manifest = PluginManifest.model_validate(manifest_payload())
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=body)))
    signals, (call,) = fetch_signals([manifest], declaration(), "req-1", lambda _: "token", http)
    return signals, call


def _call(body: Any) -> PluginCall:
    return _signals_and_call(body)[1]


def test_proposed_findings_are_kept_in_the_call_record() -> None:
    call = _call(_answer(proposed_findings=[PROPOSAL]))

    assert call.status == "ok"
    assert call.model_dump(mode="json")["proposed_findings"] == [PROPOSAL]


def test_a_call_without_proposals_is_stored_exactly_as_before() -> None:
    call = _call(_answer())

    stored = call.model_dump(mode="json")

    assert "proposed_findings" not in stored
    assert set(stored) == {
        "plugin_id",
        "plugin_version",
        "status",
        "duration_ms",
        "model_version",
        "error",
        "dropped_signals",
    }


def test_a_record_stored_before_proposals_existed_reads_as_having_none() -> None:
    stored = {
        "plugin_id": "ml-scorer",
        "plugin_version": "1.2.0",
        "status": "ok",
        "duration_ms": 12,
        "model_version": "m-1",
        "error": None,
        "dropped_signals": [],
    }

    call = PluginCall.model_validate(stored)

    assert call.proposed_findings == []
    assert call.model_dump(mode="json") == stored


def test_a_proposal_needs_only_a_type() -> None:
    proposal = ProposedFinding.model_validate({"type": "QTY.003", "unknown": "ignored"})

    assert (proposal.prefill, proposal.line_no, proposal.confidence, proposal.rationale) == (
        {},
        None,
        None,
        "",
    )


MALFORMED = [
    ("confidence-above-one", PROPOSAL | {"confidence": 1.5}),
    ("confidence-not-a-number", PROPOSAL | {"confidence": "high"}),
    ("line-zero", PROPOSAL | {"line_no": 0}),
    ("type-with-space", PROPOSAL | {"type": "VAL 001"}),
    ("empty-type", PROPOSAL | {"type": ""}),
    ("no-type", {"prefill": {}}),
    ("key-with-space", PROPOSAL | {"prefill": {"has space": "x"}}),
    ("list-value", PROPOSAL | {"prefill": {"found_value": [1]}}),
    ("boolean-value", PROPOSAL | {"prefill": {"found_value": True}}),
    ("number-above-bound", PROPOSAL | {"prefill": {"found_value": 1e16}}),
    ("integer-below-bound", PROPOSAL | {"prefill": {"found_value": -(10**15) - 1}}),
    ("long-rationale", PROPOSAL | {"rationale": "x" * 1001}),
    ("not-an-object", "VAL.001"),
]


@pytest.mark.parametrize("proposal", [case[1] for case in MALFORMED], ids=[c[0] for c in MALFORMED])
def test_a_malformed_proposal_is_dropped_and_the_answer_kept(proposal: Any) -> None:
    signals, call = _signals_and_call(_answer(proposed_findings=[proposal, PROPOSAL]))

    assert (call.status, signals) == ("ok", {"ml-scorer.p_fraud": 0.5})
    assert [item.type for item in call.proposed_findings] == ["VAL.001"]
    stored = call.model_dump(mode="json")
    assert (stored["proposals_dropped"], stored["proposals_problem"]) == (
        1,
        "1 proposed finding did not match the contract.",
    )


@pytest.mark.parametrize(
    ("proposed", "dropped", "problem"),
    [
        ("all of them", 1, "proposed_findings is not a list."),
        ({"type": "VAL.001"}, 1, "proposed_findings is not a list."),
        ([PROPOSAL] * 21, 1, "At most 20 proposed findings are kept."),
    ],
    ids=["string", "object", "too-many"],
)
def test_proposals_that_are_not_a_list_or_too_many_are_dropped(
    proposed: Any, dropped: int, problem: str
) -> None:
    signals, call = _signals_and_call(_answer(proposed_findings=proposed))

    assert (call.status, signals) == ("ok", {"ml-scorer.p_fraud": 0.5})
    assert len(call.proposed_findings) == (20 if dropped == 1 and len(proposed) == 21 else 0)
    assert (call.proposals_dropped, call.proposals_problem) == (dropped, problem)


def test_twenty_proposals_are_all_kept() -> None:
    call = _call(_answer(proposed_findings=[PROPOSAL] * 20))

    assert (len(call.proposed_findings), call.proposals_dropped) == (20, 0)


def test_the_decision_index_reads_calls_narrowly_and_ignores_proposals() -> None:
    from portorium.decisions.policy import PolicyDocument
    from portorium.index.rows import index_rows
    from tests.decision_variants import BASE_POLICY, VARIANT_POLICIES, call, stored_decision

    plain = stored_decision("decision-1", calls=[call("ml-scorer")])
    proposing = stored_decision("decision-1", calls=[call("ml-scorer")])
    proposing.plugin_calls = [plain.plugin_calls[0] | {"proposed_findings": [PROPOSAL]}]
    thresholds = PolicyDocument.model_validate(VARIANT_POLICIES[BASE_POLICY]).signal_thresholds

    assert index_rows(proposing, thresholds) == index_rows(plain, thresholds)
