"""A report never tells anyone whether its declaration was a random check (ADR 0013).

It is written from the inspection, which embeds only the officer view of its decision. The same
denylist as the officer view applies to every report response, and two reports on decisions that
differ only by the random draw are the same once identifiers, hashes, signatures and times are
masked.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.api.test_inspection_officer_view import RANDOM, VARYING, _declaration_ids, _masked
from tests.api.test_officer_view import DENIED, _keys, _leaves
from tests.inspections_support import OFFICER, active_settings, active_taxonomy, decide, opened
from tests.reports_support import delegated_by, ready, revise, signed
from tests.support import ADMIN, AUDITOR, INSPECTING_CONNECTOR, active_policy, active_rule, data

MASKED = VARYING | {
    "inspection_id",
    "report_id",
    "signed_at",
    "report_sha256",
    "frozen_inputs_sha256",
    "last_hash",
    "jws",
    "key_id",
    "revises",
}


@pytest.fixture
def pair(client: TestClient) -> list[dict[str, Any]]:
    """Two signed reports, on a decision the draw selected and on one it did not."""
    active_policy(client, random=RANDOM)
    active_rule(client)
    active_taxonomy(client)
    active_settings(client)
    ids = (next(_declaration_ids(selected=True)), next(_declaration_ids(selected=False)))
    decisions = [decide(client, declaration_id=one) for one in ids]
    full = [
        data(client.get(f"/v1/decisions/{one['id']}", headers=INSPECTING_CONNECTOR))
        for one in decisions
    ]
    assert [one["result"]["random"]["selected"] for one in full] == [True, False]
    return [signed(client, ready(client, opened(client, one["id"]))) for one in decisions]


def _responses(client: TestClient, report: dict[str, Any], headers: dict[str, str]) -> list[Any]:
    path = f"/v1/reports/{report['id']}"
    declaration = report["declaration_id"]
    decision = report["report"]["header"]["decision_id"]
    return [
        data(client.get(path, headers=headers)),
        data(client.get(path, params={"lang": "fr"}, headers=headers)),
        data(client.get("/v1/reports", params={"declaration_id": declaration}, headers=headers)),
        data(client.get(f"/v1/decisions/{decision}/reports", headers=headers)),
        data(client.post(f"{path}/verify", headers=headers)),
    ]


def test_reports_do_not_differ_when_only_the_random_draw_differs(
    client: TestClient, pair: list[dict[str, Any]]
) -> None:
    selected, not_selected = pair

    assert _masked_report(selected) == _masked_report(not_selected)
    assert _masked_report(_responses(client, selected, OFFICER)) == _masked_report(
        _responses(client, not_selected, OFFICER)
    )
    assert selected["report"]["reason_checks"] != {}


def _masked_report(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: "<masked>" if key in MASKED else _masked_report(nested)
            for key, nested in value.items()
        }
    if isinstance(value, list):
        return [_masked_report(item) for item in value]
    return _masked(value)


def test_no_report_response_names_anything_about_selection_whoever_reads_it(
    client: TestClient, pair: list[dict[str, Any]]
) -> None:
    selected = pair[0]
    draw = data(
        client.get(f"/v1/decisions/{selected['report']['header']['decision_id']}", headers=AUDITOR)
    )["result"]["random"]
    readers = [OFFICER, AUDITOR, ADMIN, delegated_by(client, OFFICER)]
    responses: list[Any] = [selected, data(revise(client, selected))]
    for headers in readers:
        responses.extend(_responses(client, selected, headers))

    for response in responses:
        assert {key for key in _keys(response) for term in DENIED if term in key} == set()
        values = list(_leaves(response))
        texts = [value for value in values if isinstance(value, str)]
        numbers = [v for v in values if isinstance(v, int | float) and not isinstance(v, bool)]
        assert not any(draw["seed_id"] in text or draw["segment"] in text for text in texts)
        assert draw["rate"] not in numbers
        assert draw["draw"] not in numbers
