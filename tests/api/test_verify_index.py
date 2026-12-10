"""A decision's index rows are written with it and checked by ``/verify``.

Statistics are counted from the index, so verification reports any index row that is missing,
extra or different from what the stored decision gives, as a mismatch on the ``index`` component.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Sequence
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import delete, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from portorium.audit.orm import AuditEntry
from portorium.decisions import service as decisions_service
from portorium.decisions import verification
from portorium.decisions.orm import Decision
from portorium.decisions.policy import SignalThreshold
from portorium.decisions.policy_orm import PolicyVersion
from portorium.index import rows, service
from portorium.index.orm import DecisionFact, DecisionRuleHit, DecisionSignalScore, RuleSet
from portorium.index.rows import Derivation, IndexRows, index_rows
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


def test_missing_index_and_altered_rule_set_are_all_reported(
    client: TestClient, plugin_hosts: FakePluginHosts, db: Session
) -> None:
    created = _flagged(client, plugin_hosts)
    fact = db.get(DecisionFact, created["id"])
    assert fact is not None
    rule_set_id = fact.rule_set_id
    db.expunge(fact)
    with tampering(db):
        for table in (DecisionSignalScore, DecisionRuleHit, DecisionFact):
            db.execute(delete(table).where(table.decision_id == created["id"]))
        db.execute(update(RuleSet).where(RuleSet.id == rule_set_id).values(rules=[]))

    verification = _verify(client, created["id"])

    assert verification["status"] == "mismatch"
    stored = {d["field"]: d["stored"] for d in verification["differences"]}
    assert stored == {
        "index.rule_set": {"id": rule_set_id, "rules": []},
        "index.decision_facts": None,
        "index.decision_rule_hits": [],
        "index.decision_signal_scores": [],
    }


@pytest.mark.parametrize(
    ("failure", "status"),
    [
        (RuntimeError("disk full"), 500),
        (IntegrityError("INSERT", {}, Exception("refused")), 409),
    ],
    ids=["any-error", "integrity-error"],
)
def test_failure_while_writing_the_index_rolls_the_decision_back(
    client: TestClient,
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
    failure: Exception,
    status: int,
) -> None:
    active_policy(client)

    def write_then_fail(*args: Any) -> None:
        service.write_index(*args)
        raise failure

    monkeypatch.setattr(decisions_service, "write_index", write_then_fail)

    response = client.post(
        "/v1/decisions", json=declaration_payload(), headers=INSPECTING_CONNECTOR
    )

    assert response.status_code == status
    created = select(AuditEntry).where(AuditEntry.action == "decision.created")
    assert db.execute(select(Decision)).all() == []
    assert db.execute(select(DecisionFact)).all() == []
    assert db.execute(select(RuleSet)).all() == []
    assert db.execute(created).all() == []


def _changed_derivation(version: int) -> Derivation:
    """Version 2 with another basis layer, standing in for a later change to the derivation."""

    def derive(decision: rows.StoredDecision, thresholds: Sequence[SignalThreshold]) -> IndexRows:
        first = rows.DERIVATIONS[2](decision, thresholds)
        fact = dataclasses.replace(first.fact, basis_layer="changed", index_version=version)
        return dataclasses.replace(first, fact=fact)

    return derive


def test_decision_keeps_verifying_with_the_index_version_it_was_written_with(
    client: TestClient, plugin_hosts: FakePluginHosts, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    earlier = _flagged(client, plugin_hosts)
    monkeypatch.setitem(rows.DERIVATIONS, 3, _changed_derivation(3))
    monkeypatch.setattr(rows, "INDEX_VERSION", 3)

    later = _decide(client, declaration_id="D-LATER")

    earlier_fact, later_fact = (
        db.get(DecisionFact, earlier["id"]),
        db.get(DecisionFact, later["id"]),
    )
    assert earlier_fact is not None
    assert later_fact is not None
    assert (earlier_fact.index_version, later_fact.index_version) == (2, 3)
    assert later_fact.basis_layer == "changed"
    for decision in (earlier, later):
        assert _verify(client, decision["id"]) == {"status": "reproduced", "differences": []}


@pytest.mark.parametrize("claimed", [3, 7], ids=["another-known-version", "unknown-version"])
def test_fact_claiming_another_index_version_is_a_mismatch(
    client: TestClient,
    plugin_hosts: FakePluginHosts,
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
    claimed: int,
) -> None:
    created = _flagged(client, plugin_hosts)
    monkeypatch.setitem(rows.DERIVATIONS, 3, _changed_derivation(3))
    with tampering(db):
        db.execute(
            update(DecisionFact)
            .where(DecisionFact.decision_id == created["id"])
            .values(index_version=claimed)
        )

    verification = _verify(client, created["id"])

    assert verification["status"] == "mismatch"
    assert _fields(verification) == {"index.decision_facts"}


def test_index_only_mismatch_under_another_engine_version_does_not_name_the_engine(
    client: TestClient, plugin_hosts: FakePluginHosts, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    created = _flagged(client, plugin_hosts)
    monkeypatch.setattr(verification, "ENGINE_VERSION", "9.9.9")
    with tampering(db):
        db.execute(delete(DecisionRuleHit).where(DecisionRuleHit.decision_id == created["id"]))

    outcome = _verify(client, created["id"])

    assert outcome["status"] == "mismatch"
    assert _fields(outcome) == {"index.decision_rule_hits"}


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


def test_index_of_a_decision_whose_policy_is_unreadable_cannot_be_recomputed(
    client: TestClient, plugin_hosts: FakePluginHosts, db: Session
) -> None:
    created = _flagged(client, plugin_hosts)
    with tampering(db):
        db.execute(
            update(PolicyVersion)
            .where(PolicyVersion.version == created["policy_version"])
            .values(document={"channels": "not a list"})
        )

    verification = _verify(client, created["id"])

    assert verification["status"] == "mismatch"
    assert {"field": "index.inputs", "stored": "unreadable", "recomputed": None} in verification[
        "differences"
    ]
