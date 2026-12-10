"""What the development seed puts in force through the API: settings, a policy, a signal provider
and rules, each written by one person and approved by another.

``seed_dev.py`` runs it after the findings list, then ``seed_declarations.py`` decides and
inspects declarations under it.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from seed_api import Api
from seed_signals import MANIFEST, PLUGIN_ID, SIGNAL

ADMIN, OTHER_ADMIN = "admin-a", "admin-b"
AUTHOR, APPROVER = "author-c", "approver-d"

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
SETTINGS = EXAMPLES / "settings" / "settings-v1.json"

SCORE = f"{PLUGIN_ID}.{SIGNAL}"
POLICY: dict[str, Any] = {
    "channels": ["green", "orange", "red"],
    "control_types": ["none", "documentary", "scanner", "physical"],
    "signal_thresholds": [
        {"signal": SCORE, "at_least": 0.85, "channel": "red", "control_type": "physical"},
        {"signal": SCORE, "at_least": 0.6, "channel": "orange", "control_type": "scanner"},
    ],
    "random": {
        "default_rate": 0.02,
        "segment_by": ["office", "flow"],
        "channel": "orange",
        "control_type": "documentary",
    },
}
"""The labels and checklists of the example settings are for these channels and control types."""


def _comparison(field: str, op: str, value: Any) -> dict[str, Any]:
    return {"type": "comparison", "field": field, "op": op, "value": value}


FOOTWEAR: dict[str, Any] = {
    "title": "Footwear, chapter 64",
    "hypothesis": "Footwear imports are frequently under-valued.",
    "expression": _comparison("hs.chapter", "equals", "64"),
    "channel": "orange",
    "control_type": "documentary",
    "scope_flows": ["import"],
    "tags": ["valuation"],
}
NEW_IMPORTER_CARS: dict[str, Any] = {
    "title": "Passenger cars imported by a new importer",
    "hypothesis": "Importers registered for under a year are used to bring in stolen cars.",
    "expression": {
        "type": "all_of",
        "children": [
            _comparison("hs.heading", "equals", "8703"),
            _comparison("importer.age_months", "less_than", 12),
        ],
    },
    "channel": "red",
    "control_type": "physical",
    "scope_flows": ["import"],
    "tags": ["vehicles", "new-importer"],
}
MIXED_ORIGIN_GARMENTS: dict[str, Any] = {
    "title": "Garments from several origins",
    "hypothesis": "Knitted garments declared from three origins or more hide transhipment.",
    "expression": {
        "type": "all_of",
        "children": [
            _comparison("lines.hs_chapters", "contains", "61"),
            _comparison("aggregated.distinct_origins", "greater_than_or_equals", 3),
        ],
    },
    "channel": "orange",
    "control_type": "documentary",
    "scope_flows": [],
    "tags": ["origin"],
}
"""Submitted, not approved: a rule waiting for review."""


def _rule(content: dict[str, Any], now: datetime) -> dict[str, Any]:
    return {
        "mandatory": False,
        "valid_from": (now - timedelta(days=30)).isoformat(),
        "valid_until": (now + timedelta(days=365)).isoformat(),
        "scope_offices": [],
        "legal_basis": None,
        **content,
    }


def _approved(api: Api, route: str, document: dict[str, Any]) -> int:
    """A version written by one administrator and approved by the other."""
    version: int = api.post(ADMIN, route, document)["version"]
    api.post(OTHER_ADMIN, f"{route}/{version}/approve")
    return version


def _submitted(api: Api, content: dict[str, Any], now: datetime) -> dict[str, Any]:
    rule: dict[str, Any] = api.post(AUTHOR, "/v1/rules", _rule(content, now))
    api.post(AUTHOR, f"/v1/rules/{rule['rule_id']}/versions/{rule['version']}/submit")
    return rule


def _published(api: Api, content: dict[str, Any], now: datetime) -> dict[str, Any]:
    rule = _submitted(api, content, now)
    path = f"/v1/rules/{rule['rule_id']}/versions/{rule['version']}/approve"
    published: dict[str, Any] = api.post(APPROVER, path)
    return published


def is_seeded(api: Api) -> bool:
    """Whether a policy was ever written: then the operations were seeded, or set up by hand."""
    return bool(api.get(ADMIN, "/v1/policies"))


def put_in_force(api: Api) -> dict[str, dict[str, Any]]:
    """Settings, the policy, the stand-in signal provider and the rules; returns the rules in
    force by name."""
    now = datetime.now(UTC)
    _approved(api, "/v1/settings", json.loads(SETTINGS.read_text(encoding="utf-8")))
    _approved(api, "/v1/policies", POLICY)
    api.post(ADMIN, "/v1/plugins", MANIFEST)
    api.post(ADMIN, f"/v1/plugins/{PLUGIN_ID}/enable", {"reason": "Development data."})
    rules = {
        "footwear": _published(api, FOOTWEAR, now),
        "cars": _published(api, NEW_IMPORTER_CARS, now),
    }
    _submitted(api, MIXED_ORIGIN_GARMENTS, now)
    return rules


def retire_stand_in(api: Api) -> None:
    """The stand-in answers only in the seed's process, so the API must stop calling it."""
    reason = "Development stand-in: it answers only while scripts/seed_dev.py runs."
    api.post(ADMIN, f"/v1/plugins/{PLUGIN_ID}/disable", {"reason": reason})
