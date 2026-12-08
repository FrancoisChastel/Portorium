"""Read what rule versions and signal thresholds flagged as of a time, from the decision index.

- A **rule version** flags a declaration when it hit any of its versions decided by ``as_of``
  (``decision_rule_hits``). It was **evaluated** on every decided version whose rule set holds
  it (``rule_sets``).
- A **threshold** is ``(signal, at_least, channel, control_type)`` of a policy. It flags a
  declaration when a version decided under a policy that holds it scored at least ``at_least``
  on its signal (``decision_signal_scores``, whose ``threshold_met`` marks every score that met
  one of its policy's thresholds). It was evaluated on every version decided under such a policy,
  whether or not the signal arrived.

For each declaration and each rule version or threshold, the first version flagged is kept, with
its segment and the channel and control type it was given. Selectivity counts decided versions:
those flagged and those evaluated, per segment. The policies a flag was decided under say whether
it recommends their default channel.

Reads only.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from portorium.decisions.policy import PolicyDocument
from portorium.index.orm import DecisionFact, DecisionRuleHit, DecisionSignalScore, RuleSet
from portorium.inspections.lists import policies
from portorium.rules.orm import RuleVersion
from portorium.statistics.units import Flag, FlagKey, RuleKey, ThresholdKey

_SHOWN = (
    DecisionFact.declaration_id,
    DecisionFact.declaration_version,
    DecisionFact.segment,
    DecisionFact.channel,
    DecisionFact.control_type,
    DecisionFact.policy_version,
)


@dataclass(slots=True)
class Flagged:
    """One rule version or threshold as of a time."""

    channel: str
    """The channel it recommends."""
    control_type: str
    title: str | None = None
    default_channels: set[str] = field(default_factory=set)
    """The default channels of the policies it flagged under."""
    flagged: Counter[str] = field(default_factory=Counter)
    """Decided versions it flagged, by segment."""
    evaluated: Counter[str] = field(default_factory=Counter)
    """Decided versions it was evaluated on, by segment."""


@dataclass(slots=True)
class FlagFacts:
    by_declaration: dict[str, dict[FlagKey, Flag]] = field(default_factory=dict)
    keys: dict[FlagKey, Flagged] = field(default_factory=dict)

    def record(self, key: FlagKey, row: Any, default_channel: str) -> None:
        """A decided version ``key`` flagged; the first per declaration is kept."""
        declaration_id, version, segment, channel, control_type, _ = row
        found = self.by_declaration.setdefault(declaration_id, {})
        if key not in found or version < found[key].version:
            found[key] = Flag(version, segment, channel, control_type)
        if key in self.keys:
            self.keys[key].flagged[segment] += 1
            self.keys[key].default_channels.add(default_channel)


def _rule_versions(session: Session, rule_id: str | None, version: int | None) -> list[RuleVersion]:
    statement = select(RuleVersion).order_by(RuleVersion.rule_id, RuleVersion.version)
    if rule_id is not None:
        statement = statement.where(RuleVersion.rule_id == rule_id)
    if version is not None:
        statement = statement.where(RuleVersion.version == version)
    return list(session.execute(statement).scalars())


def _evaluated_rules(session: Session, as_of: datetime, facts: FlagFacts) -> None:
    counted = session.execute(
        select(DecisionFact.rule_set_id, DecisionFact.segment, func.count())
        .where(DecisionFact.decided_at <= as_of)
        .group_by(DecisionFact.rule_set_id, DecisionFact.segment)
    ).all()
    sets: dict[str, list[dict[str, Any]]] = dict(
        session.execute(
            select(RuleSet.id, RuleSet.rules).where(RuleSet.id.in_({row[0] for row in counted}))
        ).all()
    )
    for rule_set_id, segment, count in counted:
        for member in sets.get(rule_set_id, []):
            flagged = facts.keys.get(RuleKey(member["rule_id"], member["version"]))
            if flagged is not None:
                flagged.evaluated[segment] += count


def rule_flags(
    session: Session, as_of: datetime, rule_id: str | None = None, version: int | None = None
) -> FlagFacts:
    """Every rule version (or those of ``rule_id``) evaluated by ``as_of``, and what each
    flagged. One ``version`` asked for is kept even if it was never evaluated."""
    known = policies(session)
    facts = FlagFacts()
    for rule in _rule_versions(session, rule_id, version):
        key = RuleKey(rule.rule_id, rule.version)
        facts.keys[key] = Flagged(rule.channel, rule.control_type, rule.title)
    _evaluated_rules(session, as_of, facts)
    if version is None:
        facts.keys = {key: item for key, item in facts.keys.items() if item.evaluated}
    hits = DecisionRuleHit
    statement = (
        select(hits.rule_id, hits.version, *_SHOWN)
        .join(DecisionFact, DecisionFact.decision_id == hits.decision_id)
        .where(DecisionFact.decided_at <= as_of)
    )
    if rule_id is not None:
        statement = statement.where(hits.rule_id == rule_id)
    if version is not None:
        statement = statement.where(hits.version == version)
    for row in session.execute(statement):
        key = RuleKey(row[0], row[1])
        if key in facts.keys:
            facts.record(key, row[2:], _default_channel(known, row[-1]))
    return facts


def _default_channel(known: dict[int, PolicyDocument], version: int) -> str:
    policy = known.get(version)
    return "" if policy is None else policy.channels[0]


def _thresholds(policy: PolicyDocument, signal: str | None) -> Iterable[ThresholdKey]:
    for item in policy.signal_thresholds:
        if signal is None or item.signal == signal:
            yield ThresholdKey(item.signal, item.at_least, item.channel, item.control_type)


def _evaluated_thresholds(
    session: Session, as_of: datetime, signal: str | None, known: dict[int, PolicyDocument]
) -> FlagFacts:
    facts = FlagFacts()
    counted = session.execute(
        select(DecisionFact.policy_version, DecisionFact.segment, func.count())
        .where(DecisionFact.decided_at <= as_of)
        .group_by(DecisionFact.policy_version, DecisionFact.segment)
    )
    for policy_version, segment, count in counted:
        policy = known.get(policy_version)
        for key in [] if policy is None else _thresholds(policy, signal):
            flagged = facts.keys.setdefault(key, Flagged(key.channel, key.control_type))
            flagged.evaluated[segment] += count
    return facts


def threshold_flags(session: Session, as_of: datetime, signal: str | None = None) -> FlagFacts:
    """Every threshold of a policy that decided something by ``as_of`` (or those on ``signal``),
    and what each flagged."""
    known = policies(session)
    facts = _evaluated_thresholds(session, as_of, signal, known)
    scores = DecisionSignalScore
    statement = (
        select(scores.signal, scores.score, *_SHOWN)
        .join(DecisionFact, DecisionFact.decision_id == scores.decision_id)
        .where(DecisionFact.decided_at <= as_of, scores.threshold_met.is_(True))
    )
    if signal is not None:
        statement = statement.where(scores.signal == signal)
    by_policy = {version: list(_thresholds(policy, signal)) for version, policy in known.items()}
    for row in session.execute(statement):
        name, score, shown = row[0], row[1], row[2:]
        policy_version: int = row[-1]
        for key in by_policy.get(policy_version, []):
            if key.signal == name and score is not None and score >= key.at_least:
                facts.record(key, shown, _default_channel(known, policy_version))
    return facts
