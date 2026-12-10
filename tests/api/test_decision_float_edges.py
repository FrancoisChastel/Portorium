"""A decision verifies whatever numbers its plugins answered with.

The audit entry of a decision binds hashes of its JSON columns. They are computed from what the
database stored, read back in the same transaction, so they are by construction what verification
reads later. PostgreSQL's JSONB does not keep every float as it came: ``-0.0`` comes back as
``0.0`` and ``1e+22`` as an integer. Scores and confidences are also normalised where they enter
(``-0.0`` is ``0.0``), and pre-filled numbers are bounded.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from portorium.plugins.client import PluginCall
from portorium.plugins.contract import ProposedFinding
from tests.conftest import FakePluginHosts
from tests.inspections_support import OFFICER, OPENING, decide, in_force
from tests.support import ADMIN, data, enabled_plugin


def _answered(client: TestClient, plugin_hosts: FakePluginHosts, answer: dict[str, Any]) -> Any:
    in_force(client)
    enabled_plugin(client)
    plugin_hosts.handlers["ml-scorer.test"] = lambda request: httpx.Response(200, json=answer)
    return decide(client)


def _proposal(**fields: Any) -> dict[str, Any]:
    return {"type": "VAL.001", "line_no": 1} | fields


EDGES = [
    ("score-negative-zero", -0.0, []),
    ("score-tiny", 5e-324, []),
    ("score-inexact", 0.1 + 0.2, []),
    ("confidence-negative-zero", 0.5, [_proposal(confidence=-0.0)]),
    ("confidence-tiny", 0.5, [_proposal(confidence=1e-300)]),
    ("prefill-bound", 0.5, [_proposal(prefill={"found_value": 1e15, "declared_value": -1e15})]),
    ("prefill-integer-bound", 0.5, [_proposal(prefill={"found_value": 10**15})]),
    ("prefill-fraction", 0.5, [_proposal(prefill={"found_value": 123456789.125})]),
]


@pytest.mark.parametrize(
    ("score", "proposals"), [case[1:] for case in EDGES], ids=[case[0] for case in EDGES]
)
def test_a_decision_with_edge_numbers_verifies_as_reproduced(
    client: TestClient, plugin_hosts: FakePluginHosts, score: float, proposals: list[Any]
) -> None:
    answer = {
        "model_version": "m-1",
        "signals": [{"name": "p_fraud", "score": score}],
        "proposed_findings": proposals,
    }
    decision = _answered(client, plugin_hosts, answer)

    verified = client.post(f"/v1/decisions/{decision['id']}/verify", headers=ADMIN)
    opened = client.post(
        f"/v1/decisions/{decision['id']}/inspection", json=OPENING, headers=OFFICER
    )

    assert data(verified) == {"status": "reproduced", "differences": []}
    assert opened.status_code == 201, opened.text
    read = client.get(f"/v1/inspections/{data(opened)['id']}", headers=OFFICER)
    assert read.status_code == 200, read.text


def test_negative_zero_is_zero_where_scores_and_confidences_enter(
    client: TestClient, plugin_hosts: FakePluginHosts
) -> None:
    answer = {
        "model_version": "m-1",
        "signals": [{"name": "p_fraud", "score": -0.0}],
        "proposed_findings": [_proposal(confidence=-0.0)],
    }
    decision = _answered(client, plugin_hosts, answer)

    full = client.get(f"/v1/decisions/{decision['id']}", headers=ADMIN)

    assert '"ml-scorer.p_fraud":0.0' in full.text.replace(" ", "")
    assert '"confidence":-0.0' not in full.text.replace(" ", "")


def test_the_binding_hashes_what_was_stored_even_for_numbers_the_database_changes(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The plugin boundary is bypassed here: whatever reaches the row, the bound hashes are those
    of what verification will read back."""
    odd = ProposedFinding.model_construct(
        type="VAL.001", prefill={"found_value": 1e22}, line_no=1, confidence=-0.0, rationale=""
    )
    call = PluginCall.model_construct(
        plugin_id="ml-scorer",
        plugin_version="1.2.0",
        status="ok",
        duration_ms=3,
        model_version="m-1",
        error=None,
        dropped_signals=[],
        proposed_findings=[odd],
    )
    monkeypatch.setattr(
        "portorium.decisions.service.fetch_signals",
        lambda *args: ({"ml-scorer.p_fraud": -0.0}, [call]),
    )
    in_force(client)
    decision = decide(client)

    verified = client.post(f"/v1/decisions/{decision['id']}/verify", headers=ADMIN)

    assert data(verified) == {"status": "reproduced", "differences": []}
