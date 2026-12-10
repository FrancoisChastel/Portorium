"""The stand-in signal provider the development seed answers for: a toy, but within the contract."""

from __future__ import annotations

import json
from typing import Any

import httpx
from seed_signals import HOST, MANIFEST, PLUGIN_ID, SIGNAL, answer, assess

from portorium.plugins.contract import PluginManifest, SignalResponse, checked_proposals
from tests.factories import declaration_payload, line


def _declaration(*lines: dict[str, Any]) -> dict[str, Any]:
    return declaration_payload(line_items=list(lines))


def test_goods_at_their_reference_value_score_nothing_and_propose_nothing() -> None:
    at_reference = line(1, hs_code="64039900", customs_value="12500", gross_weight_kg="500")

    assessed = assess(_declaration(at_reference))

    assert assessed["signals"] == [
        {"name": SIGNAL, "score": 0.0, "summary": assessed["signals"][0]["summary"]}
    ]
    assert "proposed_findings" not in assessed


def test_an_under_valued_line_gets_a_high_score_and_a_proposal_at_the_reference() -> None:
    fair = line(1, hs_code="64041900", customs_value="6400", gross_weight_kg="320")
    cheap = line(2, hs_code="64039900", customs_value="2000", gross_weight_kg="600")

    assessed = assess(_declaration(fair, cheap))

    assert assessed["signals"][0]["score"] == 0.87
    (proposal,) = assessed["proposed_findings"]
    assert (proposal["type"], proposal["line_no"], proposal["confidence"]) == ("VAL.001", 2, 0.87)
    assert proposal["prefill"] == {"declared_value": "2000", "estimated_correct_value": "15000"}
    checked = checked_proposals(SignalResponse.model_validate(assessed).proposed_findings)
    assert (len(checked.kept), checked.dropped) == (1, 0)


def test_a_line_without_weight_scores_nothing() -> None:
    weightless = line(1, gross_weight_kg="0")

    assert assess(_declaration(weightless))["signals"][0]["score"] == 0.0


def test_it_answers_the_core_on_its_own_host_only() -> None:
    body = {"contract_version": "1", "request_id": "r-1", "declaration": _declaration(line())}
    signals = httpx.Request("POST", f"http://{HOST}/v1/signals", content=json.dumps(body))
    elsewhere = httpx.Request("POST", "http://other.invalid/v1/signals", content=json.dumps(body))

    assert answer(signals).status_code == 200
    assert answer(elsewhere).status_code == 404


def test_its_manifest_is_one_the_core_accepts() -> None:
    manifest = PluginManifest.model_validate(MANIFEST)

    assert (manifest.id, manifest.signals) == (PLUGIN_ID, [SIGNAL])
