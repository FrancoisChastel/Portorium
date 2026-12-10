"""Verify a stored decision.

Five independent checks:

* **binding** — the row, its policy and its rule versions still match the
  hashes written to the audit log when they were created;
* **index** — the decision's rows in the decision index are exactly those
  its stored result gives, by the derivation version its fact records;
* **standing** — for every decision an engine that holds stored
  (0.2.0.dev0 and later, ADR 0015), and for any result that has a
  standing, the standing derived again from the declaration's lower
  versions is the one stored, none meaning none. Decisions of 0.1 were not
  held and are not checked; the engine version they record is bound by
  their audit entry;
* **unheld** — the ``unheld_control_type`` column the waiting list reads
  repeats the stored result's ``unheld`` control type;
* **replay** — the pure engine, run again on the stored snapshot, rule
  versions, signals and policy version, and held at the stored standing,
  gives the stored result. Today's rules, plugins and policy play no part.
"""

from __future__ import annotations

from typing import Any, Literal

from packaging.version import InvalidVersion, Version
from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from portorium.decisions.binding import Difference, binding_differences, rule_references
from portorium.decisions.engine import DecisionResult, decide, hold
from portorium.decisions.holding import LowerVersionsUnreadable, standing_for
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

STANDING = "standing"
HOLDING_SINCE = Version("0.2.0.dev0")
"""The first engine version that holds a decision at its standing (ADR 0015)."""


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
        stored = DecisionResult.model_validate(decision.result)
    except (ValidationError, AttributeError, TypeError):
        raise _InputsUnavailable from None
    standing = stored.standing
    if standing is not None and not document.knows(standing.channel, standing.control_type):
        # The service holds only at codes of the decision's own policy: this cannot be applied.
        raise _InputsUnavailable
    result = decide(declaration, rules, stored.signals, document, seed, decision.seed_id)
    return hold(result, standing, document)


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


def _standing_derived(session: Session, decision: Decision) -> dict[str, Any] | None:
    """The standing the declaration's lower versions give the decision, as stored."""
    policy = session.get(PolicyVersion, decision.policy_version)
    if policy is None:
        raise LowerVersionsUnreadable
    try:
        document = PolicyDocument.model_validate(policy.document)
    except ValidationError:
        raise LowerVersionsUnreadable from None
    found = standing_for(session, decision.declaration_id, decision.declaration_version, document)
    return None if found is None else found.model_dump(mode="json")


def holds_a_standing(engine_version: object) -> bool:
    """Whether an engine of this version held every decision at its standing, by PEP 440: from
    ``0.2.0.dev0``, the first development release of 0.2. A version that does not parse says
    nothing; the decision's audit entry binds the version it was stored with."""
    try:
        return Version(str(engine_version)) >= HOLDING_SINCE
    except InvalidVersion:
        return False


def standing_differences(session: Session, decision: Decision) -> list[Difference]:
    """Where the stored standing differs from the one the lower versions give, field by field
    (``standing.since_version``, ``standing.channel``, ``standing.control_type``,
    ``standing.warnings``), a missing standing counting as none, or ``standing.inputs`` when they
    cannot be read. A decision is checked when its result has a ``standing`` key or an engine
    that holds stored it."""
    result = decision.result
    if not isinstance(result, dict):
        return []
    if STANDING not in result and not holds_a_standing(decision.engine_version):
        return []
    try:
        derived = _standing_derived(session, decision) or {}
    except LowerVersionsUnreadable:
        return [Difference(field=f"{STANDING}.inputs", stored="unreadable", recomputed=None)]
    found = result.get(STANDING)
    stored = found if isinstance(found, dict) else {}
    return [
        Difference(field=f"{STANDING}.{key}", stored=stored.get(key), recomputed=derived.get(key))
        for key in sorted(stored.keys() | derived.keys())
        if stored.get(key) != derived.get(key)
    ]


def unheld_differences(decision: Decision) -> list[Difference]:
    """The column the waiting list reads must repeat the stored result's ``unheld`` control type,
    which the audit entry binds: ``unheld_control_type``, stored against what the result says."""
    result = decision.result
    unheld = result.get("unheld") if isinstance(result, dict) else None
    expected = unheld.get("control_type") if isinstance(unheld, dict) else None
    if decision.unheld_control_type == expected:
        return []
    return [
        Difference(
            field="unheld_control_type", stored=decision.unheld_control_type, recomputed=expected
        )
    ]


def _index_only(differences: list[Difference]) -> bool:
    return all(difference.field.startswith(f"{INDEX}.") for difference in differences)


def verify_decision(
    session: Session, decision: Decision, seed: bytes, seed_id: str
) -> VerificationOut:
    """Report whether the stored decision is intact and reproducible.

    Binding, the index and the standing are checked first and do not need
    the seed, so a row cannot be made unverifiable, and its tampering hidden,
    by editing its ``seed_id``. Replay needs the seed the decision was drawn
    with; when a clean row names another seed than the configured one,
    nothing more can be said.
    """
    differences = [
        *binding_differences(session, decision),
        *index_differences(session, decision),
        *standing_differences(session, decision),
        *unheld_differences(decision),
    ]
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
