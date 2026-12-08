"""A decision's index rows are written with it and checked by ``/verify``.

Statistics are counted from the index, so verification reports any index row that is missing,
extra or different from what the stored decision gives, as a mismatch on the ``index`` component.
"""

from __future__ import annotations

import dataclasses
from typing import Any

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import delete, insert, select, update
from sqlalchemy.orm import Session

from portorium.decisions.orm import Decision
from portorium.decisions.policy_orm import PolicyVersion
from portorium.index.orm import DecisionFact, DecisionRuleHit, DecisionSignalScore, RuleSet
from portorium.index.rows import index_rows
from tests.conftest import FakePluginHosts
from tests.factories import declaration_payload, policy
from tests.support import (
    AUDITOR,
    INSPECTING_CONNECTOR,
    active_policy,
    active_rule,
    data,
    enabled_plugin,
    make_settings,
    tampering,
)


def _decide(client: TestClient, **overrides: Any) -> dict[str, Any]:
    response = client.post(
        "/v1/decisions", json=declaration_payload(**overrides), headers=INSPECTING_CONNECTOR
    )
    assert response.status_code in (200, 201), response.text
    decision: dict[str, Any] = data(response)
    return decision


def _verify(client: TestClient, decision_id: str) -> dict[str, Any]:
    verification: dict[str, Any] = data(
        client.post(f"/v1/decisions/{decision_id}/verify", headers=AUDITOR)
    )
    return verification


def _fields(verification: dict[str, Any]) -> set[str]:
    return {difference["field"] for difference in verification["differences"]}


def _flagged(client: TestClient, plugin_hosts: FakePluginHosts) -> dict[str, Any]:
    """A decision with a rule hit, a score that meets a threshold, and the random draw."""
    active_policy(
        client, random={"default_rate": 1.0, "channel": "orange", "control_type": "documentary"}
    )
    active_rule(client)
    enabled_plugin(client)
    answer = {"model_version": "xgb-7", "signals": [{"name": "p_fraud", "score": 0.5}]}
    plugin_hosts.handlers["ml-scorer.test"] = lambda request: httpx.Response(200, json=answer)
    return _decide(client)


def test_decision_is_stored_with_exactly_the_index_rows_its_result_gives(
    client: TestClient, plugin_hosts: FakePluginHosts, db: Session
) -> None:
    created = _flagged(client, plugin_hosts)

    decision = db.get(Decision, created["id"])
    assert decision is not None
    expected = index_rows(decision, policy().signal_thresholds)
    fact = db.get(DecisionFact, created["id"])
    hits = db.execute(select(DecisionRuleHit)).scalars().all()
    scores = db.execute(select(DecisionSignalScore)).scalars().all()
    assert fact is not None
    assert {f.name: getattr(fact, f.name) for f in dataclasses.fields(expected.fact)} == (
        dataclasses.asdict(expected.fact)
    )
    assert (fact.selected, fact.basis_layer, fact.channel) == (True, "rules", "orange")
    assert [(hit.rule_id, hit.version) for hit in hits] == [
        (created["evaluated_rules"][0]["rule_id"], 1)
    ]
    assert [(s.signal, s.score, s.call_status, s.threshold_met) for s in scores] == [
        ("ml-scorer.p_fraud", 0.5, "ok", True)
    ]
    assert db.get(RuleSet, fact.rule_set_id) is not None
    assert _verify(client, created["id"]) == {"status": "reproduced", "differences": []}


def test_deciding_the_same_version_again_writes_no_second_index(
    client: TestClient, plugin_hosts: FakePluginHosts, db: Session
) -> None:
    first = _flagged(client, plugin_hosts)

    again = _decide(client)

    assert again["id"] == first["id"]
    assert len(db.execute(select(DecisionFact)).scalars().all()) == 1


def test_decisions_that_evaluated_the_same_rules_share_one_rule_set(
    client: TestClient, plugin_hosts: FakePluginHosts, db: Session
) -> None:
    _flagged(client, plugin_hosts)

    _decide(client, declaration_id="D-SECOND")
    _decide(client, declaration_id="D-THIRD")

    facts = db.execute(select(DecisionFact)).scalars().all()
    assert len(facts) == 3
    assert len({fact.rule_set_id for fact in facts}) == 1
    assert len(db.execute(select(RuleSet)).scalars().all()) == 1


def test_missing_rule_hit_row_is_a_mismatch_on_the_index(
    client: TestClient, plugin_hosts: FakePluginHosts, db: Session
) -> None:
    created = _flagged(client, plugin_hosts)
    with tampering(db):
        db.execute(delete(DecisionRuleHit).where(DecisionRuleHit.decision_id == created["id"]))

    verification = _verify(client, created["id"])

    assert verification["status"] == "mismatch"
    assert _fields(verification) == {"index.decision_rule_hits"}
    (difference,) = verification["differences"]
    assert difference["stored"] == []
    assert [hit["rule_id"] for hit in difference["recomputed"]] == [
        created["evaluated_rules"][0]["rule_id"]
    ]


def test_extra_signal_row_inserted_directly_is_a_mismatch_on_the_index(
    client: TestClient, plugin_hosts: FakePluginHosts, db: Session
) -> None:
    created = _flagged(client, plugin_hosts)
    forged = {
        "decision_id": created["id"],
        "position": 1,
        "plugin_id": "ml-scorer",
        "signal": "ml-scorer.p_smuggling",
        "score": 0.99,
        "call_status": "ok",
        "threshold_met": True,
    }
    db.execute(insert(DecisionSignalScore), [forged])
    db.commit()

    verification = _verify(client, created["id"])

    assert verification["status"] == "mismatch"
    assert _fields(verification) == {"index.decision_signal_scores"}


def test_fact_changed_after_the_decision_is_a_mismatch_on_the_index(
    client: TestClient, plugin_hosts: FakePluginHosts, db: Session
) -> None:
    created = _flagged(client, plugin_hosts)
    with tampering(db):
        db.execute(
            update(DecisionFact)
            .where(DecisionFact.decision_id == created["id"])
            .values(selected=False)
        )

    verification = _verify(client, created["id"])

    assert verification["status"] == "mismatch"
    assert _fields(verification) == {"index.decision_facts"}
    (difference,) = verification["differences"]
    assert (difference["stored"]["selected"], difference["recomputed"]["selected"]) == (False, True)


def test_missing_fact_and_altered_rule_set_are_both_reported(
    client: TestClient, plugin_hosts: FakePluginHosts, db: Session
) -> None:
    created = _flagged(client, plugin_hosts)
    fact = db.get(DecisionFact, created["id"])
    assert fact is not None
    rule_set_id = fact.rule_set_id
    db.expunge(fact)
    with tampering(db):
        db.execute(delete(DecisionFact).where(DecisionFact.decision_id == created["id"]))
        db.execute(update(RuleSet).where(RuleSet.id == rule_set_id).values(rules=[]))

    verification = _verify(client, created["id"])

    assert verification["status"] == "mismatch"
    assert _fields(verification) == {"index.decision_facts", "index.rule_set"}
    stored = {d["field"]: d["stored"] for d in verification["differences"]}
    assert stored == {
        "index.decision_facts": None,
        "index.rule_set": {"id": rule_set_id, "rules": []},
    }


def test_index_is_checked_even_when_the_seed_is_not_available(
    client: TestClient, plugin_hosts: FakePluginHosts, db: Session, app: FastAPI
) -> None:
    created = _flagged(client, plugin_hosts)
    with tampering(db):
        db.execute(
            delete(DecisionSignalScore).where(DecisionSignalScore.decision_id == created["id"])
        )
    app.state.context = dataclasses.replace(
        app.state.context, settings=make_settings(sampling_seed_id="seed-2027")
    )

    verification = _verify(client, created["id"])

    assert verification["status"] == "mismatch"
    assert _fields(verification) == {"index.decision_signal_scores"}


def test_index_of_a_decision_whose_policy_is_gone_cannot_be_recomputed(
    client: TestClient, plugin_hosts: FakePluginHosts, db: Session
) -> None:
    created = _flagged(client, plugin_hosts)
    with tampering(db):
        db.execute(update(Decision).where(Decision.id == created["id"]).values(policy_version=999))

    verification = _verify(client, created["id"])

    assert verification["status"] == "mismatch"
    assert {"field": "index.inputs", "stored": "unreadable", "recomputed": None} in verification[
        "differences"
    ]
    assert db.get(PolicyVersion, 999) is None


def test_decision_without_signals_or_plugins_has_no_score_rows(
    client: TestClient, db: Session
) -> None:
    active_policy(client, signal_thresholds=[])

    created = _decide(client)

    scores = db.execute(select(DecisionSignalScore)).scalars().all()
    assert scores == []
    assert _verify(client, created["id"]) == {"status": "reproduced", "differences": []}


def test_index_of_an_unreadable_result_cannot_be_recomputed(
    client: TestClient, plugin_hosts: FakePluginHosts, db: Session
) -> None:
    created = _flagged(client, plugin_hosts)
    with tampering(db):
        db.execute(update(Decision).where(Decision.id == created["id"]).values(result={}))

    verification = _verify(client, created["id"])

    assert verification["status"] == "mismatch"
    assert {"field": "index.inputs", "stored": "unreadable", "recomputed": None} in verification[
        "differences"
    ]
