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
from portorium.plugins.contract import PluginManifest, ProposedFinding, SignalResponse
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


def _call(body: Any) -> PluginCall:
    manifest = PluginManifest.model_validate(manifest_payload())
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=body)))
    _, (call,) = fetch_signals([manifest], declaration(), "req-1", lambda _: "token", http)
    return call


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


@pytest.mark.parametrize(
    "proposal",
    [
        PROPOSAL | {"confidence": 1.5},
        PROPOSAL | {"line_no": 0},
        PROPOSAL | {"type": "VAL 001"},
        PROPOSAL | {"type": ""},
        PROPOSAL | {"prefill": {"has space": "x"}},
        PROPOSAL | {"prefill": {"found_value": [1]}},
        PROPOSAL | {"prefill": {"found_value": True}},
        PROPOSAL | {"rationale": "x" * 1001},
    ],
    ids=[
        "confidence-above-one",
        "line-zero",
        "type-with-space",
        "empty-type",
        "key-with-space",
        "list-value",
        "boolean-value",
        "long-rationale",
    ],
)
def test_a_malformed_proposal_makes_the_answer_invalid(proposal: dict[str, Any]) -> None:
    call = _call(_answer(proposed_findings=[proposal]))

    assert call.status == "invalid_response"
    assert call.proposed_findings == []


def test_at_most_twenty_proposals_are_accepted() -> None:
    assert SignalResponse.model_validate(_answer(proposed_findings=[PROPOSAL] * 20))

    call = _call(_answer(proposed_findings=[PROPOSAL] * 21))

    assert call.status == "invalid_response"


def test_the_decision_index_reads_calls_narrowly_and_ignores_proposals() -> None:
    from portorium.decisions.policy import PolicyDocument
    from portorium.index.rows import index_rows
    from tests.decision_variants import BASE_POLICY, VARIANT_POLICIES, call, stored_decision

    plain = stored_decision("decision-1", calls=[call("ml-scorer")])
    proposing = stored_decision("decision-1", calls=[call("ml-scorer")])
    proposing.plugin_calls = [plain.plugin_calls[0] | {"proposed_findings": [PROPOSAL]}]
    thresholds = PolicyDocument.model_validate(VARIANT_POLICIES[BASE_POLICY]).signal_thresholds

    assert index_rows(proposing, thresholds) == index_rows(plain, thresholds)
