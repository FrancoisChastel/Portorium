from __future__ import annotations

import logging
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.support import AUDITOR, AUTHOR, bearer, draft_rule, submit_rule

LOGGER = "portorium.error_handlers"


def _denials(caplog: pytest.LogCaptureFixture) -> list[dict[str, Any]]:
    return [r.__dict__ for r in caplog.records if r.getMessage() == "access_denied"]


def test_unauthenticated_request_is_logged_as_a_warning(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        response = client.get("/v1/rules", headers={"Authorization": "Bearer forged.token.value"})

    (denial,) = _denials(caplog)
    assert denial["levelname"] == "WARNING"
    assert (denial["status"], denial["code"]) == (401, "unauthenticated")
    assert (denial["method"], denial["path"]) == ("GET", "/v1/rules")
    assert denial["request_id"] == response.headers["X-Request-ID"]
    assert denial["subject"] is None
    assert "forged.token.value" not in caplog.text


def test_forbidden_request_is_logged_with_the_subject_and_never_the_token(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    token = AUDITOR["Authorization"].removeprefix("Bearer ")

    with caplog.at_level(logging.WARNING, logger=LOGGER):
        response = client.post("/v1/rules", json={}, headers=AUDITOR)

    (denial,) = _denials(caplog)
    assert (denial["status"], denial["code"]) == (403, "forbidden")
    assert (denial["method"], denial["path"]) == ("POST", "/v1/rules")
    assert denial["subject"] == "auditor-eve"
    assert denial["request_id"] == response.headers["X-Request-ID"]
    assert token not in caplog.text
    assert token.split(".")[2] not in caplog.text


def test_separation_of_duties_refusal_is_logged_with_the_subject(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    rule = draft_rule(client)
    submit_rule(client, rule)
    both_roles = bearer("author-ann", "rule_author", "rule_approver")
    path = f"/v1/rules/{rule['rule_id']}/versions/1/approve"

    with caplog.at_level(logging.WARNING, logger=LOGGER):
        client.post(path, headers=both_roles)

    (denial,) = _denials(caplog)
    assert (denial["status"], denial["code"]) == (403, "separation_of_duties")
    assert (denial["subject"], denial["path"]) == ("author-ann", path)


def test_allowed_and_other_failed_requests_are_not_logged_as_denials(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        client.get("/v1/rules", headers=AUTHOR)
        client.get("/v1/rules/R-0000000000", headers=AUTHOR)
        client.post("/v1/rules", json={}, headers=AUTHOR)

    assert _denials(caplog) == []
