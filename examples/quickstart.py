"""Walk through Portorium's governed decision flow against a running instance.

Four people take part, because nobody approves their own work:

    alice, bob   risk administrators   draft and approve the decision policy
    carol        rule author           writes and submits a rule
    dave         rule approver         publishes it

Then a connector sends a declaration and receives its channel, but not the
reasons: a system that can submit any declaration must not be able to probe the
rules or the random control group. An officer reads the reasons, but is never told
whether the random control group selected the declaration. An auditor sees the draw,
and checks that the decision can be reproduced and that the audit log is intact.

    connector    integrator            submits the declaration, gets the outcome
    frank        verifier              reads what to check and why
    erin         auditor               sees the draw, verifies the decision and the audit chain

Usage (evaluation stack running, see README):

    python3 examples/quickstart.py            # tokens minted inside the api container
    python3 examples/quickstart.py --local    # tokens minted with `uv run portorium`

Set PORTORIUM_URL if the API is not on http://localhost:8000, and
PORTORIUM_TOKEN_COMMAND to mint tokens some other way.

Only the standard library is used. Development sign-in must be enabled.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta
from typing import Any

BASE_URL = os.environ.get("PORTORIUM_URL", "http://localhost:8000").rstrip("/")
TOKEN_COMMANDS = {
    "compose": "docker compose exec -T api portorium dev-token",
    "local": "uv run portorium dev-token",
}

POLICY = {
    "channels": ["green", "orange", "red"],
    "control_types": ["none", "documentary", "scanner", "physical"],
    "random": {"default_rate": 0.02, "channel": "orange", "control_type": "documentary"},
}


def say(message: str) -> None:
    sys.stdout.write(message + "\n")


class Person:
    """Someone signed in with a development token."""

    def __init__(self, name: str, roles: str, token_command: str) -> None:
        self.name = name
        command = [*shlex.split(token_command), "--sub", name, "--roles", roles]
        self._token = subprocess.run(  # noqa: S603 - fixed command, see TOKEN_COMMANDS
            command, check=True, capture_output=True, text=True
        ).stdout.strip()

    def call(self, method: str, path: str, body: Any = None) -> tuple[int, dict[str, Any]]:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(  # noqa: S310 - BASE_URL is the operator's own instance
            BASE_URL + path, data=data, method=method
        )
        request.add_header("Authorization", f"Bearer {self._token}")
        request.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, json.load(error)

    def do(self, method: str, path: str, body: Any = None) -> Any:
        """Call the API and return ``data``, stopping the walk-through on an error."""
        status, envelope = self.call(method, path, body)
        if status >= 400:
            raise SystemExit(f"{self.name}: {method} {path} -> {status} {envelope['error']}")
        return envelope["data"]


def rule_body(now: datetime) -> dict[str, Any]:
    return {
        "title": "New importer, low-value footwear",
        "hypothesis": "Importers registered for under a year under-declare footwear value.",
        "channel": "orange",
        "control_type": "documentary",
        "valid_from": (now - timedelta(days=1)).isoformat(),
        "valid_until": (now + timedelta(days=180)).isoformat(),
        "expression": {
            "type": "all_of",
            "children": [
                {"type": "comparison", "field": "hs.chapter", "op": "equals", "value": "64"},
                {
                    "type": "comparison",
                    "field": "importer.age_months",
                    "op": "less_than",
                    "value": 12,
                },
                {
                    "type": "comparison",
                    "field": "derived.value_per_kg",
                    "op": "less_than",
                    "value": 25,
                },
            ],
        },
    }


def declaration_body(now: datetime) -> dict[str, Any]:
    return {
        "declaration_id": f"QS-{now:%Y%m%d%H%M%S}",
        "version": 1,
        "office": "MAIN",
        "flow": "import",
        "registered_at": now.isoformat(),
        "importer": {
            "id": "IMP-0042",
            "name": "Example Trading",
            "registered_on": (now - timedelta(days=90)).date().isoformat(),
        },
        "currency": "USD",
        "fob_value": "9000",
        "cif_value": "10000",
        "line_items": [
            {
                "line_no": 1,
                "hs_code": "64039900",
                "description": "Leather footwear",
                "customs_value": "10000",
                "gross_weight_kg": "500",
                "origin_country": "AA",
            }
        ],
    }


def publish_policy(alice: Person, bob: Person) -> None:
    say("1. Policy")
    version = alice.do("POST", "/v1/policies", POLICY)["version"]
    say(f"   alice drafted policy version {version}")
    status, envelope = alice.call("POST", f"/v1/policies/{version}/approve")
    say(f"   alice tries to approve her own draft -> {status} {envelope['error']['code']}")
    bob.do("POST", f"/v1/policies/{version}/approve")
    say(f"   bob approved it; policy version {version} is active")


def publish_rule(carol: Person, dave: Person, now: datetime) -> str:
    say("2. Rule")
    rule = carol.do("POST", "/v1/rules", rule_body(now))
    path = f"/v1/rules/{rule['rule_id']}/versions/{rule['version']}"
    carol.do("POST", f"{path}/submit")
    say(f"   carol wrote and submitted {rule['rule_id']}")
    dave.do("POST", f"{path}/approve")
    say("   dave approved it; the rule is active")
    return str(rule["rule_id"])


def decide(connector: Person, now: datetime) -> str:
    say("3. Decision")
    declaration = declaration_body(now)
    decision = connector.do("POST", "/v1/decisions", declaration)
    say(f"   {declaration['declaration_id']} -> {decision['channel']} / {decision['control_type']}")
    say(f"   the connector is told the outcome only: {', '.join(sorted(decision))}")
    again = connector.do("POST", "/v1/decisions", declaration)
    say(f"   sent again -> same decision: {again['id'] == decision['id']}")
    return str(decision["id"])


def inspect(frank: Person, decision_id: str) -> None:
    say("4. Reasons")
    view = frank.do("GET", f"/v1/decisions/{decision_id}")
    say(f"   frank, an officer, is told: {view['channel']} / {view['control_type']}, because")
    for reason in view["reasons"]:
        if reason["kind"] == "signal":
            say(f"     {reason['signal']} scored {reason['score']}")
            continue
        say(f"     {reason['rule_id']} {reason['title']}")
        for trigger in reason["triggers"]:
            say(
                f"       {trigger['field']} {trigger['op']} {trigger['expected']}"
                f" (actual {trigger['actual']})"
            )
    say(f"   services that failed: {view['services_unavailable'] or 'none'}")
    say("   he is not told whether the random control group selected it")


def audit(erin: Person, decision_id: str) -> None:
    say("5. Audit")
    draw = erin.do("GET", f"/v1/decisions/{decision_id}")["result"]["random"]
    say(
        f"   erin sees the random draw: selected={draw['selected']}"
        f" (segment {draw['segment']}, rate {draw['rate']})"
    )
    verification = erin.do("POST", f"/v1/decisions/{decision_id}/verify")
    say(f"   decision recomputed from stored inputs: {verification['status']}")
    chain = erin.do("GET", "/v1/audit/verify")
    say(f"   audit chain valid: {chain['valid']} ({chain['entries']} entries)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--local", action="store_true", help="mint tokens with uv run portorium")
    default_command = TOKEN_COMMANDS["local" if parser.parse_args().local else "compose"]
    token_command = os.environ.get("PORTORIUM_TOKEN_COMMAND", default_command)
    now = datetime.now(UTC).replace(microsecond=0)

    def person(name: str, roles: str) -> Person:
        return Person(name, roles, token_command)

    say(f"Portorium at {BASE_URL}")
    publish_policy(person("alice", "risk_admin"), person("bob", "risk_admin"))
    publish_rule(person("carol", "rule_author"), person("dave", "rule_approver"), now)
    decision_id = decide(person("connector", "integrator"), now)
    inspect(person("frank", "verifier"), decision_id)
    audit(person("erin", "auditor"), decision_id)


if __name__ == "__main__":
    main()
