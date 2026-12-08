"""Verify a stored decision.

Three independent checks:

* **binding** — the row, its policy and its rule versions still match the
  hashes written to the audit log when they were created;
* **index** — the decision's rows in the decision index are exactly those
  its stored result gives, by the derivation version its fact records;
* **replay** — the pure engine, run again on the stored snapshot, rule
  versions, signals and policy version, gives the stored result. Today's
  rules, plugins and policy play no part.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from portorium.decisions.binding import Difference, binding_differences, rule_references
from portorium.decisions.engine import DecisionResult, decide
from portorium.decisions.orm import Decision
from portorium.decisions.policy import PolicyDocument
from portorium.decisions.policy_orm import PolicyVersion
from portorium.decisions.service import ENGINE_VERSION
from portorium.declarations.models import Declaration
from portorium.index.service import COMPONENT as INDEX
from portorium.index.service import index_differences
from portorium.rules.models import EffectiveRule
from portorium.rules.orm import RuleVersion
from portorium.rules.service import to_effective


class VerificationOut(BaseModel):
    status: Literal["reproduced", "mismatch", "seed_unavailable"]
    differences: list[Difference]


class _InputsUnavailable(Exception):
    """A stored input is missing or no longer readable."""


def _stored_rules(session: Session, decision: Decision) -> list[EffectiveRule]:
    rules = []
    for key in rule_references(decision):
        rule = session.get(RuleVersion, key)
        if rule is None:
            raise _InputsUnavailable
        rules.append(to_effective(rule))
    return rules


def _recompute(session: Session, decision: Decision, seed: bytes) -> DecisionResult:
    policy = session.get(PolicyVersion, decision.policy_version)
    if policy is None:
        raise _InputsUnavailable
    try:
        declaration = Declaration.model_validate(decision.declaration)
        document = PolicyDocument.model_validate(policy.document)
        rules = _stored_rules(session, decision)
        signals = DecisionResult.model_validate(decision.result).signals
    except (ValidationError, AttributeError, TypeError):
        raise _InputsUnavailable from None
    return decide(declaration, rules, signals, document, seed, decision.seed_id)


def _result_differences(decision: Decision, recomputed: DecisionResult) -> list[Difference]:
    fresh = recomputed.model_dump(mode="json")
    pairs: list[tuple[str, Any, Any]] = [
        (f"result.{key}", decision.result.get(key), fresh.get(key))
        for key in sorted(fresh.keys() | decision.result.keys())
    ]
    pairs += [
        ("channel", decision.channel, recomputed.outcome.channel),
        ("control_type", decision.control_type, recomputed.outcome.control_type),
        ("baseline_channel", decision.baseline_channel, recomputed.baseline.channel),
        (
            "baseline_control_type",
            decision.baseline_control_type,
            recomputed.baseline.control_type,
        ),
    ]
    return [
        Difference(field=field, stored=stored, recomputed=again)
        for field, stored, again in pairs
        if stored != again
    ]


def _replay_differences(session: Session, decision: Decision, seed: bytes) -> list[Difference]:
    try:
        recomputed = _recompute(session, decision, seed)
    except _InputsUnavailable:
        return [Difference(field="inputs", stored="unreadable", recomputed=None)]
    return _result_differences(decision, recomputed)


def _index_only(differences: list[Difference]) -> bool:
    return all(difference.field.startswith(f"{INDEX}.") for difference in differences)


def verify_decision(
    session: Session, decision: Decision, seed: bytes, seed_id: str
) -> VerificationOut:
    """Report whether the stored decision is intact and reproducible.

    Binding and the index are checked first and do not need the seed, so a
    row cannot be made unverifiable, and its tampering hidden, by editing its
    ``seed_id``. Replay needs the seed the decision was drawn with; when a
    clean row names another seed than the configured one, nothing more can
    be said.
    """
    differences = binding_differences(session, decision) + index_differences(session, decision)
    seed_available = decision.seed_id == seed_id
    if not differences and not seed_available:
        return VerificationOut(status="seed_unavailable", differences=[])
    if seed_available:
        differences += _replay_differences(session, decision, seed)
    if not differences:
        return VerificationOut(status="reproduced", differences=[])
    if decision.engine_version != ENGINE_VERSION and not _index_only(differences):
        # A newer engine may legitimately decide differently; the reader needs
        # to know the comparison was made across versions. The index has its own
        # version, so a difference there says nothing about the engine.
        differences.append(
            Difference(
                field="engine_version", stored=decision.engine_version, recomputed=ENGINE_VERSION
            )
        )
    return VerificationOut(status="mismatch", differences=differences)
