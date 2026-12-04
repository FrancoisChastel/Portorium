from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.factories import comparison
from tests.support import (
    APPROVER,
    AUTHOR,
    OTHER_AUTHOR,
    active_policy,
    active_rule,
    approve_rule,
    bearer,
    data,
    draft_rule,
    error,
    rule_payload,
    submit_rule,
)

AUTHOR_WHO_ALSO_APPROVES = bearer("author-ann", "rule_author", "rule_approver")
SUBMITTER_WHO_ALSO_APPROVES = bearer("author-abe", "rule_author", "rule_approver")
OTHER_APPROVER = bearer("approver-gus", "rule_approver")


def _path(rule: dict[str, Any], action: str = "") -> str:
    base = f"/v1/rules/{rule['rule_id']}/versions/{rule['version']}"
    return f"{base}/{action}" if action else base


def _rule_ref(rule_id: str) -> dict[str, Any]:
    return {"type": "rule_ref", "rule_id": rule_id}


def _status(client: TestClient, rule: dict[str, Any]) -> str:
    status: str = data(client.get(_path(rule), headers=AUTHOR))["status"]
    return status


def _new_version(client: TestClient, rule: dict[str, Any], **content: Any) -> dict[str, Any]:
    response = client.post(
        f"/v1/rules/{rule['rule_id']}/versions", json=rule_payload(**content), headers=AUTHOR
    )
    assert response.status_code == 201, response.text
    version: dict[str, Any] = data(response)
    return version


# --- submit --------------------------------------------------------------------------


def test_submitting_a_draft_puts_it_in_review(client: TestClient) -> None:
    rule = draft_rule(client)

    response = client.post(_path(rule, "submit"), headers=OTHER_AUTHOR)

    assert response.status_code == 200
    submitted = data(response)
    assert (submitted["status"], submitted["submitted_by"]) == ("in_review", "author-abe")
    assert submitted["submitted_at"] is not None


def test_submitting_twice_is_a_conflict(client: TestClient) -> None:
    rule = draft_rule(client)
    submit_rule(client, rule)

    response = submit_rule(client, rule)

    assert response.status_code == 409
    assert error(response)["code"] == "conflict"


def test_submit_is_refused_when_a_referenced_rule_has_no_active_version(
    client: TestClient,
) -> None:
    target = draft_rule(client)
    rule = draft_rule(client, expression=_rule_ref(target["rule_id"]))

    response = submit_rule(client, rule)

    assert response.status_code == 409
    assert error(response)["details"] == {"missing_rules": [target["rule_id"]]}
    assert _status(client, rule) == "draft"


def test_submit_is_refused_when_a_referenced_rule_does_not_exist(client: TestClient) -> None:
    rule = draft_rule(client, expression=_rule_ref("R-FFFFFFFFFF"))

    response = submit_rule(client, rule)

    assert response.status_code == 409


def test_submit_is_accepted_when_the_referenced_rule_is_active(client: TestClient) -> None:
    target = active_rule(client)
    rule = draft_rule(client, expression=_rule_ref(target["rule_id"]))

    assert submit_rule(client, rule).status_code == 200


def test_submit_is_refused_when_it_would_close_a_reference_cycle(client: TestClient) -> None:
    first = active_rule(client)
    second = active_rule(client, expression=_rule_ref(first["rule_id"]))
    looping = _new_version(client, first, expression=_rule_ref(second["rule_id"]))

    response = submit_rule(client, looping)

    assert response.status_code == 409
    assert set(error(response)["details"]["cycle"]) == {first["rule_id"], second["rule_id"]}


def test_submit_is_refused_when_a_rule_refers_to_itself(client: TestClient) -> None:
    rule = active_rule(client)
    looping = _new_version(client, rule, expression=_rule_ref(rule["rule_id"]))

    response = submit_rule(client, looping)

    assert response.status_code == 409


def test_submit_checks_the_active_policy_vocabulary(client: TestClient) -> None:
    active_policy(client)
    unknown_channel = draft_rule(client, channel="purple")
    unknown_control = draft_rule(client, control_type="xray")
    known = draft_rule(client, channel="red", control_type="physical")

    responses = [submit_rule(client, r) for r in (unknown_channel, unknown_control, known)]

    assert [response.status_code for response in responses] == [422, 422, 200]
    assert error(responses[0])["code"] == "invalid_request"
    assert "purple" in error(responses[0])["message"]


def test_submit_accepts_any_vocabulary_while_no_policy_is_active(client: TestClient) -> None:
    rule = draft_rule(client, channel="purple", control_type="xray")

    assert submit_rule(client, rule).status_code == 200


# --- approve and reject --------------------------------------------------------------


def test_approval_by_someone_else_activates_the_version(client: TestClient) -> None:
    rule = draft_rule(client)
    submit_rule(client, rule)

    response = client.post(_path(rule, "approve"), json={"comment": "ok"}, headers=APPROVER)

    assert response.status_code == 200
    approved = data(response)
    assert approved["status"] == "active"
    assert (approved["reviewed_by"], approved["review_comment"]) == ("approver-bo", "ok")


def test_author_cannot_approve_their_own_version(client: TestClient) -> None:
    rule = draft_rule(client)
    submit_rule(client, rule)

    response = client.post(_path(rule, "approve"), headers=AUTHOR_WHO_ALSO_APPROVES)

    assert response.status_code == 403
    assert error(response)["code"] == "separation_of_duties"
    assert _status(client, rule) == "in_review"


def test_submitter_cannot_approve_the_version_they_submitted(client: TestClient) -> None:
    rule = draft_rule(client)
    client.post(_path(rule, "submit"), headers=OTHER_AUTHOR)

    response = client.post(_path(rule, "approve"), headers=SUBMITTER_WHO_ALSO_APPROVES)

    assert response.status_code == 403
    assert error(response)["code"] == "separation_of_duties"


def test_approving_a_new_version_supersedes_the_previous_one(client: TestClient) -> None:
    first = active_rule(client)
    second = _new_version(client, first, title="Second")
    submit_rule(client, second)

    response = approve_rule(client, second)

    assert response.status_code == 200
    assert _status(client, first) == "superseded"
    assert _status(client, second) == "active"


def test_approving_a_new_version_supersedes_a_paused_one(client: TestClient) -> None:
    first = active_rule(client)
    client.post(_path(first, "pause"), json={"reason": "noise"}, headers=APPROVER)
    second = _new_version(client, first)
    submit_rule(client, second)

    approve_rule(client, second)

    assert _status(client, first) == "superseded"


def test_approval_rechecks_references_that_changed_since_submission(client: TestClient) -> None:
    target = active_rule(client)
    rule = draft_rule(client, expression=_rule_ref(target["rule_id"]))
    submit_rule(client, rule)
    client.post(_path(target, "retire"), json={"reason": "obsolete"}, headers=APPROVER)

    response = approve_rule(client, rule)

    assert response.status_code == 409
    assert _status(client, rule) == "in_review"


def test_rejection_needs_a_comment(client: TestClient) -> None:
    rule = draft_rule(client)
    submit_rule(client, rule)

    without = client.post(_path(rule, "reject"), json={}, headers=APPROVER)
    blank = client.post(_path(rule, "reject"), json={"comment": "  "}, headers=APPROVER)
    response = client.post(_path(rule, "reject"), json={"comment": "too broad"}, headers=APPROVER)

    assert (without.status_code, blank.status_code) == (422, 422)
    assert response.status_code == 200
    rejected = data(response)
    assert (rejected["status"], rejected["review_comment"]) == ("rejected", "too broad")


def test_rejected_version_cannot_be_approved_but_a_new_version_can_be_written(
    client: TestClient,
) -> None:
    rule = draft_rule(client)
    submit_rule(client, rule)
    client.post(_path(rule, "reject"), json={"comment": "too broad"}, headers=APPROVER)

    approval = approve_rule(client, rule)
    successor = _new_version(client, rule)

    assert approval.status_code == 409
    assert (successor["version"], successor["status"]) == (2, "draft")


# --- the identity check, pinned on each of the two identities ------------------------

CREATOR_AS_APPROVER = bearer("author-ann", "rule_author", "rule_approver")
SUBMITTER_AS_APPROVER = bearer("author-abe", "rule_approver")
THIRD_PERSON = bearer("approver-gus", "rule_approver")


def _created_by_ann_submitted_by_abe(client: TestClient) -> dict[str, Any]:
    rule = draft_rule(client)
    submitted = data(client.post(_path(rule, "submit"), headers=OTHER_AUTHOR))
    assert (submitted["created_by"], submitted["submitted_by"]) == ("author-ann", "author-abe")
    return rule


@pytest.mark.parametrize(
    "headers",
    [CREATOR_AS_APPROVER, SUBMITTER_AS_APPROVER],
    ids=["creator-who-did-not-submit", "submitter-who-did-not-create"],
)
def test_neither_the_creator_nor_the_submitter_can_approve(
    client: TestClient, headers: dict[str, str]
) -> None:
    rule = _created_by_ann_submitted_by_abe(client)

    response = client.post(_path(rule, "approve"), headers=headers)

    assert response.status_code == 403
    assert error(response)["code"] == "separation_of_duties"
    assert _status(client, rule) == "in_review"


@pytest.mark.parametrize(
    "headers",
    [CREATOR_AS_APPROVER, SUBMITTER_AS_APPROVER],
    ids=["creator-who-did-not-submit", "submitter-who-did-not-create"],
)
def test_neither_the_creator_nor_the_submitter_can_resume(
    client: TestClient, headers: dict[str, str]
) -> None:
    rule = _created_by_ann_submitted_by_abe(client)
    assert client.post(_path(rule, "approve"), headers=THIRD_PERSON).status_code == 200
    client.post(_path(rule, "pause"), json={"reason": "check"}, headers=THIRD_PERSON)

    response = client.post(_path(rule, "resume"), headers=headers)

    assert response.status_code == 403
    assert error(response)["code"] == "separation_of_duties"
    assert _status(client, rule) == "paused"


def test_a_third_person_can_approve_and_resume(client: TestClient) -> None:
    rule = _created_by_ann_submitted_by_abe(client)

    approved = client.post(_path(rule, "approve"), headers=THIRD_PERSON)
    client.post(_path(rule, "pause"), json={"reason": "check"}, headers=APPROVER)
    resumed = client.post(_path(rule, "resume"), headers=THIRD_PERSON)

    assert (approved.status_code, resumed.status_code) == (200, 200)
    assert _status(client, rule) == "active"


# --- pause, resume, retire -----------------------------------------------------------


def test_pausing_needs_a_reason_and_an_active_version(client: TestClient) -> None:
    rule = active_rule(client)
    draft = draft_rule(client)

    without = client.post(_path(rule, "pause"), json={}, headers=APPROVER)
    paused = client.post(_path(rule, "pause"), json={"reason": "false positives"}, headers=APPROVER)
    again = client.post(_path(rule, "pause"), json={"reason": "again"}, headers=APPROVER)
    on_draft = client.post(_path(draft, "pause"), json={"reason": "x"}, headers=APPROVER)

    assert without.status_code == 422
    assert (paused.status_code, data(paused)["status"]) == (200, "paused")
    assert (again.status_code, on_draft.status_code) == (409, 409)


def test_resuming_is_refused_for_the_author_and_allowed_for_another_approver(
    client: TestClient,
) -> None:
    rule = active_rule(client)
    client.post(_path(rule, "pause"), json={"reason": "check"}, headers=APPROVER)

    by_author = client.post(_path(rule, "resume"), headers=AUTHOR_WHO_ALSO_APPROVES)
    by_other = client.post(_path(rule, "resume"), headers=OTHER_APPROVER)

    assert by_author.status_code == 403
    assert error(by_author)["code"] == "separation_of_duties"
    assert (by_other.status_code, data(by_other)["status"]) == (200, "active")


def test_resuming_a_version_that_is_not_paused_is_a_conflict(client: TestClient) -> None:
    rule = active_rule(client)

    assert client.post(_path(rule, "resume"), headers=OTHER_APPROVER).status_code == 409


@pytest.mark.parametrize("paused_first", [False, True])
def test_retiring_an_active_or_paused_version(client: TestClient, paused_first: bool) -> None:
    rule = active_rule(client)
    if paused_first:
        client.post(_path(rule, "pause"), json={"reason": "check"}, headers=APPROVER)

    without = client.post(_path(rule, "retire"), json={}, headers=APPROVER)
    response = client.post(_path(rule, "retire"), json={"reason": "obsolete"}, headers=APPROVER)
    again = client.post(_path(rule, "retire"), json={"reason": "obsolete"}, headers=APPROVER)

    assert without.status_code == 422
    assert (response.status_code, data(response)["status"]) == (200, "retired")
    assert again.status_code == 409


# --- immutability --------------------------------------------------------------------


@pytest.mark.parametrize("stage", ["in_review", "active", "paused", "retired", "rejected"])
def test_content_cannot_change_once_a_version_has_left_draft(
    client: TestClient, stage: str
) -> None:
    rule = draft_rule(client)
    submit_rule(client, rule)
    if stage == "rejected":
        client.post(_path(rule, "reject"), json={"comment": "no"}, headers=APPROVER)
    elif stage != "in_review":
        approve_rule(client, rule)
    if stage == "paused":
        client.post(_path(rule, "pause"), json={"reason": "check"}, headers=APPROVER)
    if stage == "retired":
        client.post(_path(rule, "retire"), json={"reason": "obsolete"}, headers=APPROVER)
    assert _status(client, rule) == stage

    changed = rule_payload(expression=comparison("hs.chapter", "equals", "99"))
    response = client.put(_path(rule), json=changed, headers=AUTHOR)

    assert response.status_code == 409
    stored = data(client.get(_path(rule), headers=AUTHOR))
    assert stored["expression"] == comparison("hs.chapter", "equals", "64")
