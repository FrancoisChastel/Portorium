"""Builders for test data. Every argument has a sensible default."""

from __future__ import annotations

from typing import Any

from portorium.decisions.policy import PolicyDocument
from portorium.declarations.models import Declaration
from portorium.rules.expression import parse_expression
from portorium.rules.models import EffectiveRule

SEED = b"portorium-test-seed-0123456789abcdef"
SEED_ID = "test-seed-1"


def line(line_no: int = 1, **overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "line_no": line_no,
        "hs_code": "64039900",
        "description": "Leather footwear",
        "customs_value": "10000",
        "gross_weight_kg": "500",
        "origin_country": "VN",
        "quantity": "1000",
        "unit": "pair",
    }
    return base | overrides


def declaration_payload(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "declaration_id": "D-2026-000001",
        "version": 1,
        "office": "NBO",
        "flow": "import",
        "regime_code": "IM4",
        "registered_at": "2026-06-15T09:30:00+00:00",
        "importer": {"id": "IMP-1", "name": "Acme Trading", "registered_on": "2025-12-20"},
        "declarant": {"id": "DCL-1", "name": "Swift Brokers"},
        "exporter": {"name": "Saigon Shoes Co"},
        "currency": "KES",
        "fob_value": "9000",
        "cif_value": "10000",
        "container_ids": ["MSKU1234567"],
        "line_items": [line()],
    }
    return base | overrides


def declaration(**overrides: Any) -> Declaration:
    return Declaration.model_validate(declaration_payload(**overrides))


def comparison(field: str, op: str, value: Any) -> dict[str, Any]:
    return {"type": "comparison", "field": field, "op": op, "value": value}


def rule(
    rule_id: str,
    expression: dict[str, Any],
    channel: str = "orange",
    control_type: str = "documentary",
    mandatory: bool = False,
    version: int = 1,
) -> EffectiveRule:
    return EffectiveRule(
        rule_id=rule_id,
        version=version,
        title=f"Rule {rule_id}",
        expression=parse_expression(expression),
        channel=channel,
        control_type=control_type,
        mandatory=mandatory,
    )


def policy_payload(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "channels": ["green", "orange", "red"],
        "control_types": ["none", "documentary", "scanner", "physical"],
        "signal_thresholds": [
            {
                "signal": "ml-scorer.p_fraud",
                "at_least": 0.7,
                "channel": "red",
                "control_type": "physical",
            },
            {
                "signal": "ml-scorer.p_fraud",
                "at_least": 0.4,
                "channel": "orange",
                "control_type": "documentary",
            },
        ],
        "random": {"default_rate": 0.0, "channel": "orange", "control_type": "documentary"},
    }
    return base | overrides


def policy(**overrides: Any) -> PolicyDocument:
    return PolicyDocument.model_validate(policy_payload(**overrides))
