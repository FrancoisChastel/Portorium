from __future__ import annotations

import re
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.factories import comparison
from tests.support import (
    APPROVER,
    AUDITOR,
    AUTHOR,
    OTHER_AUTHOR,
    active_rule,
    bearer,
    data,
    draft_rule,
    error,
    iso,
    rule_payload,
)


def test_creating_a_rule_returns_version_one_as_a_draft(client: TestClient) -> None:
    response = client.post("/v1/rules", json=rule_payload(), headers=AUTHOR)

    assert response.status_code == 201
    body = response.json()
    assert body["error"] is None
    assert body["meta"] is None
    rule = body["data"]
    assert re.fullmatch(r"R-[0-9A-F]{10}", rule["rule_id"])
    assert (rule["version"], rule["status"], rule["created_by"]) == (1, "draft", "author-ann")
    assert rule["expression"] == comparison("hs.chapter", "equals", "64")
    assert rule["submitted_by"] is None
    assert rule["reviewed_by"] is None


def test_two_rules_get_different_ids(client: TestClient) -> None:
    assert draft_rule(client)["rule_id"] != draft_rule(client)["rule_id"]


@pytest.mark.parametrize(
    ("expression", "fragment"),
    [
        (comparison("no.such.feature", "equals", "x"), "Unknown feature"),
        (comparison("hs.chapter", "less_than", "64"), "cannot be used"),
        (comparison("declaration.customs_value", "greater_than", "many"), "number"),
    ],
)
def test_expression_that_cannot_evaluate_is_refused_with_its_issues(
    client: TestClient, expression: dict[str, Any], fragment: str
) -> None:
    response = client.post("/v1/rules", json=rule_payload(expression=expression), headers=AUTHOR)

    assert response.status_code == 422
    problem = error(response)
    assert problem["code"] == "invalid_request"
    assert problem["details"][0]["path"] == "node[0]"
    assert fragment in problem["details"][0]["message"]


@pytest.mark.parametrize(
    "overrides",
    [
        {"expression": {"type": "comparison", "field": "hs.chapter"}},
        {"expression": {"type": "all_of", "children": []}},
        {"hypothesis": "   "},
        {"title": ""},
        {"title": "x" * 201},
        {"valid_until": None},
        {"valid_from": "2026-01-01T00:00:00"},
        {"channel": "Not A Code"},
        {"scope_flows": ["smuggling"]},
        {"unexpected": True},
    ],
    ids=[
        "incomplete-comparison",
        "empty-group",
        "blank-hypothesis",
        "empty-title",
        "long-title",
        "no-expiry",
        "naive-timestamp",
        "bad-channel-code",
        "unknown-flow",
        "unknown-field",
    ],
)
def test_malformed_content_is_refused(client: TestClient, overrides: dict[str, Any]) -> None:
    response = client.post("/v1/rules", json=rule_payload(**overrides), headers=AUTHOR)

    assert response.status_code == 422
    problem = error(response)
    assert problem["code"] == "invalid_request"
    assert all(set(item) == {"path", "message"} for item in problem["details"])


def test_non_mandatory_rule_must_expire_after_it_starts(client: TestClient) -> None:
    moment = iso(10)
    payload = rule_payload(valid_from=moment, valid_until=moment)

    response = client.post("/v1/rules", json=payload, headers=AUTHOR)

    assert response.status_code == 422
    assert "valid_until" in error(response)["details"][0]["message"]


def test_mandatory_rule_may_have_no_expiry(client: TestClient) -> None:
    rule = draft_rule(client, mandatory=True, valid_until=None)

    assert rule["mandatory"] is True
    assert rule["valid_until"] is None


def test_author_can_replace_the_content_of_their_draft(client: TestClient) -> None:
    rule = draft_rule(client)
    path = f"/v1/rules/{rule['rule_id']}/versions/1"

    response = client.put(path, json=rule_payload(title="Renamed"), headers=AUTHOR)

    assert response.status_code == 200
    assert data(response)["title"] == "Renamed"
    assert data(client.get(path, headers=AUTHOR))["title"] == "Renamed"
    assert data(response)["created_by"] == "author-ann"


def test_nobody_else_can_rewrite_a_draft(client: TestClient) -> None:
    rule = draft_rule(client)
    path = f"/v1/rules/{rule['rule_id']}/versions/1"
    author_and_approver = bearer("author-abe", "rule_author", "rule_approver")

    by_other_author = client.put(path, json=rule_payload(title="Hijacked"), headers=OTHER_AUTHOR)
    by_future_approver = client.put(
        path, json=rule_payload(title="Hijacked"), headers=author_and_approver
    )

    assert (by_other_author.status_code, by_future_approver.status_code) == (403, 403)
    assert error(by_other_author)["code"] == "forbidden"
    assert data(client.get(path, headers=AUTHOR))["title"] == "Footwear, chapter 64"


def test_someone_who_did_not_write_a_draft_cannot_edit_then_approve_it(
    client: TestClient,
) -> None:
    rule = draft_rule(client)
    path = f"/v1/rules/{rule['rule_id']}/versions/1"
    second_person = bearer("author-abe", "rule_author", "rule_approver")
    rewritten = rule_payload(expression=comparison("hs.chapter", "equals", "01"))

    edit = client.put(path, json=rewritten, headers=second_person)
    client.post(f"{path}/submit", headers=AUTHOR)
    approval = client.post(f"{path}/approve", headers=second_person)

    assert edit.status_code == 403
    assert approval.status_code == 200
    assert data(approval)["expression"] == comparison("hs.chapter", "equals", "64")


def test_replacing_content_validates_it_again(client: TestClient) -> None:
    rule = draft_rule(client)
    bad = rule_payload(expression=comparison("no.such.feature", "equals", "x"))

    response = client.put(f"/v1/rules/{rule['rule_id']}/versions/1", json=bad, headers=AUTHOR)

    assert response.status_code == 422


def test_new_version_is_refused_while_one_is_still_open(client: TestClient) -> None:
    rule = draft_rule(client)

    response = client.post(
        f"/v1/rules/{rule['rule_id']}/versions", json=rule_payload(), headers=AUTHOR
    )

    assert response.status_code == 409
    assert error(response)["code"] == "conflict"


def test_unknown_rule_or_version_is_not_found(client: TestClient) -> None:
    rule = draft_rule(client)
    missing = [
        client.get("/v1/rules/R-0000000000", headers=AUTHOR),
        client.get(f"/v1/rules/{rule['rule_id']}/versions/7", headers=AUTHOR),
        client.post("/v1/rules/R-0000000000/versions", json=rule_payload(), headers=AUTHOR),
        client.put("/v1/rules/R-0000000000/versions/1", json=rule_payload(), headers=AUTHOR),
        client.post("/v1/rules/R-0000000000/versions/1/submit", headers=AUTHOR),
    ]

    assert [response.status_code for response in missing] == [404] * 5
    assert error(missing[0])["code"] == "not_found"


def test_rule_endpoint_returns_the_latest_version(client: TestClient) -> None:
    rule = active_rule(client)
    newer = client.post(
        f"/v1/rules/{rule['rule_id']}/versions", json=rule_payload(title="v2"), headers=AUTHOR
    )

    latest = data(client.get(f"/v1/rules/{rule['rule_id']}", headers=AUDITOR))

    assert newer.status_code == 201
    assert (latest["version"], latest["title"], latest["status"]) == (2, "v2", "draft")


def test_listing_shows_latest_versions_or_every_version_in_a_status(client: TestClient) -> None:
    published = active_rule(client)
    client.post(f"/v1/rules/{published['rule_id']}/versions", json=rule_payload(), headers=AUTHOR)
    draft_only = draft_rule(client)

    everything = client.get("/v1/rules", headers=AUTHOR)
    active = client.get("/v1/rules", params={"status": "active"}, headers=AUTHOR)
    paged = client.get("/v1/rules", params={"limit": 1, "offset": 1}, headers=AUTHOR)

    listed = {(r["rule_id"], r["version"]) for r in data(everything)}
    assert listed == {(published["rule_id"], 2), (draft_only["rule_id"], 1)}
    assert everything.json()["meta"] == {"total": 2, "limit": 50, "offset": 0}
    assert [(r["rule_id"], r["version"]) for r in data(active)] == [(published["rule_id"], 1)]
    assert len(data(paged)) == 1
    assert paged.json()["meta"] == {"total": 2, "limit": 1, "offset": 1}


def test_listing_rejects_an_unknown_status(client: TestClient) -> None:
    response = client.get("/v1/rules", params={"status": "published"}, headers=AUTHOR)

    assert response.status_code == 422


def test_feature_catalogue_lists_paths_types_and_allowed_operators(client: TestClient) -> None:
    features = {f["path"]: f for f in data(client.get("/v1/features", headers=APPROVER))}

    chapter = features["hs.chapter"]
    assert chapter["type"] == "string"
    assert chapter["description"]
    assert "starts_with" in chapter["operators"]
    assert "less_than" not in chapter["operators"]
    assert "greater_than" in features["declaration.customs_value"]["operators"]
    assert features["lines.hs_codes"]["type"] == "string_list"
