"""Helpers for the API tests of statistics: inspect a decision to a chosen result through the
real inspection and report routes, and read figures from a response."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from tests.inspections_support import OFFICER, opened
from tests.reports_support import signed, write
from tests.support import bearer, data

ANALYST = bearer("analyst-kim", "rule_author")
VALUATION = {
    "type": "VAL.001",
    "line_no": 1,
    "fields": {"declared_value": "10000", "found_value": "15000"},
}
"""An undervaluation: an infraction of high severity, so a material one."""
NOT_PERFORMED = {"result": "not_performed", "reason": "goods_unavailable", "note": "Gone."}


def inspect(
    client: TestClient,
    decision_id: str,
    *,
    irregular: bool = False,
    severity: str | None = None,
    performed: bool = True,
    headers: dict[str, str] = OFFICER,
) -> dict[str, Any]:
    """Open, answer and sign an inspection of ``decision_id``: an undervaluation when
    ``irregular`` (of ``severity`` when given), or not performed."""
    inspection = opened(client, decision_id, headers)
    answer = "confirmed" if performed else "not_checked"
    for check in inspection["draft"]["reason_checks"]:
        event = {"kind": "reason_checked", "reason": check["reason"], "answer": answer}
        inspection = write(client, inspection, event, headers)
    control = inspection["decision"]["control_type"] if performed else "none"
    details = {"kind": "details_updated", "control_performed": control}
    inspection = write(client, inspection, details, headers)
    if irregular:
        finding = VALUATION | ({} if severity is None else {"severity": severity})
        inspection = write(
            client, inspection, {"kind": "findings_added", "findings": [finding]}, headers
        )
    if not performed:
        outcome = {"kind": "outcome_declared", "outcome": NOT_PERFORMED}
        inspection = write(client, inspection, outcome, headers)
    return signed(client, inspection, headers)


def performance(client: TestClient, rule: dict[str, Any], **params: str) -> dict[str, Any]:
    path = f"/v1/rules/{rule['rule_id']}/versions/{rule['version']}/performance"
    response = client.get(path, params=params, headers=ANALYST)
    assert response.status_code == 200, response.text
    result: dict[str, Any] = data(response)["rule"]
    return result


def cell(rule: dict[str, Any], control_type: str = "documentary") -> dict[str, Any]:
    """The figures of ``rule`` within ``control_type``."""
    found: list[dict[str, Any]] = [
        item for item in rule["by_control_type"] if item["control_type"] == control_type
    ]
    (single,) = found
    return single
