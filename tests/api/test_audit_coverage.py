"""Every route that changes state writes exactly one audit entry, in the same transaction.

The exception is drafting an inspection: those routes append an event to the inspection's own
hash-chained log instead, so autosaves never take the audit log's lock. Opening, taking over and
signing an inspection, and opening a revision of its report, are audited."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from portorium.audit.orm import AuditEntry
from portorium.inspections.orm import InspectionEvent
from portorium.orm import Base
from tests.factories import (
    declaration_payload,
    policy_payload,
    settings_payload,
    taxonomy_payload,
)
from tests.inspections_support import OFFICER, OPENING, OTHER_OFFICER, decide, in_force, opened
from tests.reports_support import ready, signed
from tests.suggest_support import SUGGESTER
from tests.support import (
    ADMIN,
    APPROVER,
    AUTHOR,
    INTEGRATOR,
    OTHER_ADMIN,
    active_policy,
    active_rule,
    data,
    draft_rule,
    enabled_plugin,
    manifest_payload,
    rule_payload,
    submit_rule,
)

Call = tuple[str, str, Any, dict[str, str]]
"""method, path, JSON body, headers"""
ASSISTANT = {
    "id": "legal-assistant",
    "kind": "assistant",
    "signals": [],
    "base_url": "http://legal.test",
}


def _version_path(rule: dict[str, Any], action: str = "") -> str:
    base = f"/v1/rules/{rule['rule_id']}/versions/{rule['version']}"
    return f"{base}/{action}" if action else base


def _create_rule(client: TestClient) -> Call:
    return "POST", "/v1/rules", rule_payload(), AUTHOR


def _create_version(client: TestClient) -> Call:
    rule = active_rule(client)
    return "POST", f"/v1/rules/{rule['rule_id']}/versions", rule_payload(), AUTHOR


def _update_draft(client: TestClient) -> Call:
    return "PUT", _version_path(draft_rule(client)), rule_payload(title="Edited"), AUTHOR


def _submit(client: TestClient) -> Call:
    return "POST", _version_path(draft_rule(client), "submit"), None, AUTHOR


def _in_review(client: TestClient) -> dict[str, Any]:
    rule = draft_rule(client)
    submit_rule(client, rule)
    return rule


def _approve(client: TestClient) -> Call:
    return "POST", _version_path(_in_review(client), "approve"), None, APPROVER


def _reject(client: TestClient) -> Call:
    return "POST", _version_path(_in_review(client), "reject"), {"comment": "no"}, APPROVER


def _pause(client: TestClient) -> Call:
    return "POST", _version_path(active_rule(client), "pause"), {"reason": "noise"}, APPROVER


def _resume(client: TestClient) -> Call:
    rule = active_rule(client)
    client.post(_version_path(rule, "pause"), json={"reason": "noise"}, headers=APPROVER)
    return "POST", _version_path(rule, "resume"), None, APPROVER


def _retire(client: TestClient) -> Call:
    return "POST", _version_path(active_rule(client), "retire"), {"reason": "old"}, APPROVER


def _create_policy(client: TestClient) -> Call:
    return "POST", "/v1/policies", policy_payload(), ADMIN


def _draft_policy(client: TestClient) -> int:
    version: int = data(client.post("/v1/policies", json=policy_payload(), headers=ADMIN))[
        "version"
    ]
    return version


def _approve_policy(client: TestClient) -> Call:
    return "POST", f"/v1/policies/{_draft_policy(client)}/approve", None, OTHER_ADMIN


def _reject_policy(client: TestClient) -> Call:
    path = f"/v1/policies/{_draft_policy(client)}/reject"
    return "POST", path, {"comment": "no"}, OTHER_ADMIN


def _create_taxonomy(client: TestClient) -> Call:
    return "POST", "/v1/taxonomies", taxonomy_payload(), ADMIN


def _draft_taxonomy(client: TestClient) -> int:
    response = client.post("/v1/taxonomies", json=taxonomy_payload(), headers=ADMIN)
    version: int = data(response)["version"]
    return version


def _approve_taxonomy(client: TestClient) -> Call:
    return "POST", f"/v1/taxonomies/{_draft_taxonomy(client)}/approve", None, OTHER_ADMIN


def _reject_taxonomy(client: TestClient) -> Call:
    path = f"/v1/taxonomies/{_draft_taxonomy(client)}/reject"
    return "POST", path, {"comment": "no"}, OTHER_ADMIN


def _create_settings(client: TestClient) -> Call:
    return "POST", "/v1/settings", settings_payload(), ADMIN


def _draft_settings(client: TestClient) -> int:
    response = client.post("/v1/settings", json=settings_payload(), headers=ADMIN)
    version: int = data(response)["version"]
    return version


def _approve_settings(client: TestClient) -> Call:
    return "POST", f"/v1/settings/{_draft_settings(client)}/approve", None, OTHER_ADMIN


def _reject_settings(client: TestClient) -> Call:
    path = f"/v1/settings/{_draft_settings(client)}/reject"
    return "POST", path, {"comment": "no"}, OTHER_ADMIN


def _register_plugin(client: TestClient) -> Call:
    return "POST", "/v1/plugins", manifest_payload(), ADMIN


def _replace_manifest(client: TestClient) -> Call:
    enabled_plugin(client)
    return "PUT", "/v1/plugins/ml-scorer", manifest_payload(version="2.0.0"), ADMIN


def _enable_plugin(client: TestClient) -> Call:
    client.post("/v1/plugins", json=manifest_payload(), headers=ADMIN)
    return "POST", "/v1/plugins/ml-scorer/enable", {"reason": "evaluated"}, ADMIN


def _disable_plugin(client: TestClient) -> Call:
    enabled_plugin(client)
    return "POST", "/v1/plugins/ml-scorer/disable", {"reason": "drift"}, ADMIN


def _issue_token(client: TestClient) -> Call:
    enabled_plugin(client, **ASSISTANT)
    return "POST", "/v1/plugins/legal-assistant/token", None, AUTHOR


def _decide(client: TestClient) -> Call:
    active_policy(client)
    return "POST", "/v1/decisions", declaration_payload(), INTEGRATOR


def _waiting(client: TestClient) -> dict[str, Any]:
    in_force(client)
    return decide(client)


def _open_inspection(client: TestClient) -> Call:
    return "POST", f"/v1/decisions/{_waiting(client)['id']}/inspection", OPENING, OFFICER


def _start_next(client: TestClient) -> Call:
    _waiting(client)
    return "POST", "/v1/inspections/next", None, OFFICER


def _inspection(client: TestClient) -> dict[str, Any]:
    result: dict[str, Any] = opened(client, _waiting(client)["id"])
    return result


def _take_over(client: TestClient) -> Call:
    path = f"/v1/inspections/{_inspection(client)['id']}/take-over"
    return "POST", path, {"expected_sequence": 1, "reason": "Covering."}, OTHER_OFFICER


def _sign(client: TestClient) -> Call:
    inspection = ready(client, _inspection(client))
    path = f"/v1/inspections/{inspection['id']}/sign"
    return "POST", path, {"expected_sequence": inspection["sequence"]}, OFFICER


def _revise(client: TestClient) -> Call:
    report = signed(client, ready(client, _inspection(client)))
    path = f"/v1/reports/{report['id']}/revise"
    return "POST", path, {"reason": "The laboratory answered."}, OTHER_OFFICER


MUTATIONS: dict[str, Callable[[TestClient], Call]] = {
    "rule.created": _create_rule,
    "rule.version_created": _create_version,
    "rule.updated": _update_draft,
    "rule.submitted": _submit,
    "rule.approved": _approve,
    "rule.rejected": _reject,
    "rule.paused": _pause,
    "rule.resumed": _resume,
    "rule.retired": _retire,
    "policy.created": _create_policy,
    "policy.approved": _approve_policy,
    "policy.rejected": _reject_policy,
    "taxonomy.created": _create_taxonomy,
    "taxonomy.approved": _approve_taxonomy,
    "taxonomy.rejected": _reject_taxonomy,
    "settings.created": _create_settings,
    "settings.approved": _approve_settings,
    "settings.rejected": _reject_settings,
    "plugin.registered": _register_plugin,
    "plugin.updated": _replace_manifest,
    "plugin.enabled": _enable_plugin,
    "plugin.disabled": _disable_plugin,
    "plugin.token_issued": _issue_token,
    "decision.created": _decide,
    "inspection.opened": _open_inspection,
    "inspection.taken_over": _take_over,
    "inspection.signed": _sign,
    "inspection.revision_opened": _revise,
}
AUDITED = [
    *((action, action, build) for action, build in MUTATIONS.items()),
    ("inspection.opened-by-start-next", "inspection.opened", _start_next),
]
"""(case, the audit action it writes, how to make the request)."""


def _drafting(action: str, **body: Any) -> Callable[[TestClient], Call]:
    def build(client: TestClient) -> Call:
        path = f"/v1/inspections/{_inspection(client)['id']}/{action}"
        return "POST", path, {"expected_sequence": 1, **body}, OFFICER

    return build


def _suggest(client: TestClient) -> Call:
    """A suggestion is recorded whatever the plugin answers; here it cannot be reached."""
    enabled_plugin(client, **SUGGESTER)
    return _drafting("suggest", text="Two cartons short.", locale="en")(client)


DRAFTING: dict[str, Callable[[TestClient], Call]] = {
    "events": _drafting("events", event={"kind": "time_note_added", "note": "Arrived."}),
    "pause": _drafting("pause"),
    "pending": _drafting("pending", reason="valuation_query", expected_on="2026-12-31"),
    "suggest": _suggest,
}
"""Routes that write an inspection's own chain instead of the audit log. ``resume`` is one too;
it follows a pause, so it is covered with it below."""


def _actions(db: Session) -> list[str]:
    db.expire_all()
    return list(db.execute(select(AuditEntry.action).order_by(AuditEntry.seq)).scalars())


def _everything(db: Session) -> dict[str, list[tuple[Any, ...]]]:
    """Every row of every table, to prove that nothing at all changed."""
    db.expire_all()
    snapshot = {}
    for table in Base.metadata.sorted_tables:
        rows = db.execute(select(table)).all()
        snapshot[table.name] = sorted((tuple(row) for row in rows), key=repr)
    db.rollback()
    return snapshot


def test_the_table_covers_every_route_that_changes_state(client: TestClient) -> None:
    documented = {
        (method.upper(), path)
        for path, operations in client.get("/openapi.json").json()["paths"].items()
        for method in operations
        if method.upper() != "GET"
    }

    # Verification reads and reports: the two non-GET routes that change nothing. (Development
    # sign-in, when opted in, only signs a token; see test_dev_sign_in.)
    verifications = {
        ("POST", "/v1/decisions/{decision_id}/verify"),
        ("POST", "/v1/reports/{report_id}/verify"),
    }
    assert len(documented - verifications) == len(AUDITED) + len(DRAFTING) + len(["resume"])
    assert verifications <= documented


@pytest.mark.parametrize(
    ("action", "build"), [case[1:] for case in AUDITED], ids=[c[0] for c in AUDITED]
)
def test_mutating_route_writes_its_audit_action_exactly_once(
    client: TestClient, db: Session, action: str, build: Callable[[TestClient], Call]
) -> None:
    method, path, body, headers = build(client)
    before = _actions(db)

    response = client.request(method, path, json=body, headers=headers)

    assert response.status_code in {200, 201}, response.text
    assert _actions(db) == [*before, action]
    assert data(client.get("/v1/audit/verify", headers=ADMIN))["valid"] is True


@pytest.mark.parametrize("build", [case[2] for case in AUDITED], ids=[c[0] for c in AUDITED])
def test_change_is_not_persisted_when_its_audit_entry_cannot_be_written(
    client: TestClient,
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
    build: Callable[[TestClient], Call],
) -> None:
    method, path, body, headers = build(client)
    before = _everything(db)

    def refuse(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("the audit log cannot be written")

    with monkeypatch.context() as patched:
        patched.setattr("portorium.audit.service.append", refuse)
        response = client.request(method, path, json=body, headers=headers)

    assert response.status_code == 500
    assert _everything(db) == before


def _events(db: Session) -> list[str]:
    db.expire_all()
    statement = select(InspectionEvent.kind).order_by(InspectionEvent.sequence)
    return list(db.execute(statement).scalars())


@pytest.mark.parametrize("route", sorted(DRAFTING))
def test_drafting_appends_one_event_to_the_inspection_and_nothing_to_the_audit_log(
    client: TestClient, db: Session, route: str
) -> None:
    method, path, body, headers = DRAFTING[route](client)
    audited, events = _actions(db), _events(db)

    response = client.request(method, path, json=body, headers=headers)

    assert response.status_code == 200, response.text
    assert _actions(db) == audited
    assert len(_events(db)) == len(events) + 1


def test_resuming_appends_one_event_and_nothing_to_the_audit_log(
    client: TestClient, db: Session
) -> None:
    method, path, body, headers = DRAFTING["pause"](client)
    client.request(method, path, json=body, headers=headers)
    audited = _actions(db)

    response = client.post(
        path.replace("/pause", "/resume"), json={"expected_sequence": 2}, headers=headers
    )

    assert response.status_code == 200, response.text
    assert (_actions(db), _events(db)) == (audited, ["opened", "paused", "resumed"])
