"""A stand-in signal provider for the development seed, answered in the seed's own process.

The core calls every enabled signal provider during a decision. The seed registers this one and
answers its calls with ``answer`` through an ``httpx.MockTransport``, so the decisions it takes
carry signals and proposed findings without a plugin service running. The seed disables the
plugin when it is done: the API that ``make dev`` starts cannot reach it.

The heuristic is a toy, as in ``examples/plugins/value_outlier``: the further a declaration's
value per kilogram falls below a fixed reference for its main tariff chapter, the higher the score.
At ``PROPOSAL_SCORE`` or above it proposes an under-valuation of the line with the lowest value per
kilogram, estimated at the reference.
"""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

import httpx

PLUGIN_ID = "dev-valuation"
SIGNAL = "undervaluation"
MODEL_VERSION = "dev-valuation-0.1.0"
HOST = "dev-valuation.invalid"

MANIFEST: dict[str, Any] = {
    "id": PLUGIN_ID,
    "name": "Valuation scorer (development stand-in)",
    "version": "0.1.0",
    "kind": "signal_provider",
    "base_url": f"http://{HOST}",
    "contract_version": "1",
    "description": (
        "Development stand-in answered by scripts/seed_dev.py while it seeds. A toy heuristic: "
        "value per kilogram against a fixed reference per tariff chapter."
    ),
    "license": "AGPL-3.0-or-later",
    "signals": [SIGNAL],
    "timeout_ms": 1500,
    "health_path": "/health",
}

REFERENCE_PER_KG = {"61": Decimal(30), "64": Decimal(25), "85": Decimal(120), "87": Decimal(10)}
"""The value per kilogram below which a chapter's lines look under-valued."""
DEFAULT_REFERENCE_PER_KG = Decimal(20)
PROPOSAL_SCORE = 0.6
VALUATION = "VAL.001"
"""Under-valuation (price), a type of the example findings list."""


def _reference(line: dict[str, Any]) -> Decimal:
    return REFERENCE_PER_KG.get(str(line["hs_code"])[:2], DEFAULT_REFERENCE_PER_KG)


def _per_kg(line: dict[str, Any]) -> Decimal | None:
    weight = Decimal(str(line.get("gross_weight_kg") or 0))
    return Decimal(str(line["customs_value"])) / weight if weight > 0 else None


def _line_score(line: dict[str, Any]) -> float:
    per_kg = _per_kg(line)
    if per_kg is None:
        return 0.0
    shortfall = 1 - per_kg / _reference(line)
    return round(float(min(Decimal(1), max(Decimal(0), shortfall))), 2)


def _proposal(line: dict[str, Any], score: float) -> dict[str, Any]:
    estimate = (_reference(line) * Decimal(str(line["gross_weight_kg"]))).quantize(Decimal(1))
    return {
        "type": VALUATION,
        "line_no": line["line_no"],
        "prefill": {
            "declared_value": str(line["customs_value"]),
            "estimated_correct_value": str(estimate),
        },
        "confidence": score,
        "rationale": (
            f"Value per kilogram is {round(score * 100)}% below the reference for chapter "
            f"{str(line['hs_code'])[:2]}."
        ),
    }


def assess(declaration: dict[str, Any]) -> dict[str, Any]:
    """The plugin's answer for ``declaration``: one score, and a proposal when it is high."""
    lines: list[dict[str, Any]] = declaration["line_items"]
    scored = [(_line_score(line), line) for line in lines]
    score, worst = max(scored, key=lambda item: item[0])
    signal = {
        "name": SIGNAL,
        "score": score,
        "summary": "Toy heuristic: value per kilogram against a fixed reference per chapter.",
    }
    answer: dict[str, Any] = {
        "contract_version": "1",
        "model_version": MODEL_VERSION,
        "signals": [signal],
    }
    if score >= PROPOSAL_SCORE:
        answer["proposed_findings"] = [_proposal(worst, score)]
    return answer


def answer(request: httpx.Request) -> httpx.Response:
    """Plays the plugin's host for the core's plugin client."""
    if request.url.host != HOST or request.url.path != "/v1/signals":
        return httpx.Response(404)
    body = json.loads(request.content)
    return httpx.Response(200, json=assess(body["declaration"]))
