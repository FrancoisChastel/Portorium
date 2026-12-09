"""Read what rule versions and signal thresholds flagged as of a time, from the decision index.

- A **rule version** flags a declaration when it hit any of its versions decided by ``as_of``
  (``decision_rule_hits``). It was **evaluated** on every decided version whose rule set holds
  it (``rule_sets``).
- A **threshold** is ``(signal, at_least, channel, control_type)`` of a policy. It flags a
  declaration when a version decided under a policy that holds it scored at least ``at_least``
  on its signal (``decision_signal_scores``, whose ``threshold_met`` marks every score that met
  one of its policy's thresholds). It was evaluated on every version decided under such a policy,
  whether or not the signal arrived.

Reading is in two steps, so that a page of a long list costs a page: ``rule_keys`` and
``threshold_keys`` list what was evaluated, with where (``Evaluated``) and how many decided
versions per segment; ``hits`` then reads what the keys of one page flagged: for each declaration
the first version flagged, with its segment and the channel and control type it was given, the
decided versions flagged per segment, and the default channels of the policies they were decided
under, which say whether a key recommends the default channel.

Reads only.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from portorium.decisions.policy import PolicyDocument
from portorium.index.orm import DecisionFact, DecisionRuleHit, DecisionSignalScore, RuleSet
from portorium.rules.orm import RuleVersion
from portorium.statistics.units import Evaluated, Flag, FlagKey, RuleKey, ThresholdKey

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
    evaluated_in: Evaluated = field(default_factory=Evaluated)
    """The rule sets or policy versions that hold it."""
    evaluated: Counter[str] = field(default_factory=Counter)
    """Decided versions it was evaluated on, by segment."""
    flagged: Counter[str] = field(default_factory=Counter)
    """Decided versions it flagged, by segment (read with the hits)."""
    default_channels: set[str] = field(default_factory=set)
    """The default channels of the policies it flagged under (read with the hits)."""


Flags = dict[str, dict[FlagKey, Flag]]
"""For each declaration, the first version each key flagged."""


def _record(
    flags: Flags, keys: Mapping[FlagKey, Flagged], key: FlagKey, row: Any, default: str
) -> None:
    declaration_id, version, segment, channel, control_type, _ = row
    found = flags.setdefault(declaration_id, {})
    if key not in found or version < found[key].version:
        found[key] = Flag(version, segment, channel, control_type)
    keys[key].flagged[segment] += 1
    keys[key].default_channels.add(default)


def _default_channel(known: Mapping[int, PolicyDocument], version: int) -> str:
    policy = known.get(version)
    return "" if policy is None else policy.channels[0]


def rule_keys(
    session: Session, as_of: datetime, rule_id: str | None = None, version: int | None = None
) -> dict[FlagKey, Flagged]:
    """Every rule version (or those of ``rule_id``) evaluated by ``as_of``, by key. One
    ``version`` asked for is kept even if it was never evaluated."""
    statement = select(RuleVersion).order_by(RuleVersion.rule_id, RuleVersion.version)
    if rule_id is not None:
        statement = statement.where(RuleVersion.rule_id == rule_id)
    if version is not None:
        statement = statement.where(RuleVersion.version == version)
    keys: dict[FlagKey, Flagged] = {
        RuleKey(rule.rule_id, rule.version): Flagged(rule.channel, rule.control_type, rule.title)
        for rule in session.execute(statement).scalars()
    }
    counted = session.execute(
        select(DecisionFact.rule_set_id, DecisionFact.segment, func.count())
        .where(DecisionFact.decided_at <= as_of)
        .group_by(DecisionFact.rule_set_id, DecisionFact.segment)
    ).all()
    wanted = {row[0] for row in counted}
    sets = session.execute(select(RuleSet.id, RuleSet.rules).where(RuleSet.id.in_(wanted)))
    holding: dict[FlagKey, set[str]] = {}
    for rule_set_id, members in sets:
        for member in members:
            holding.setdefault(RuleKey(member["rule_id"], member["version"]), set()).add(
                rule_set_id
            )
    for rule_set_id, segment, count in counted:
        for key, flagged in keys.items():
            if rule_set_id in holding.get(key, ()):
                flagged.evaluated[segment] += count
    for key, flagged in keys.items():
        flagged.evaluated_in = Evaluated(rule_sets=frozenset(holding.get(key, ())))
    if version is None:
        keys = {key: item for key, item in keys.items() if item.evaluated}
    return keys


def _thresholds(policy: PolicyDocument, signal: str | None) -> Iterable[ThresholdKey]:
    for item in policy.signal_thresholds:
        if signal is None or item.signal == signal:
            yield ThresholdKey(item.signal, item.at_least, item.channel, item.control_type)


def threshold_keys(
    session: Session,
    as_of: datetime,
    known: Mapping[int, PolicyDocument],
    signal: str | None = None,
) -> dict[FlagKey, Flagged]:
    """Every threshold of a policy that decided something by ``as_of`` (or those on
    ``signal``), by key."""
    keys: dict[FlagKey, Flagged] = {}
    holding: dict[FlagKey, set[int]] = {}
    counted = session.execute(
        select(DecisionFact.policy_version, DecisionFact.segment, func.count())
        .where(DecisionFact.decided_at <= as_of)
        .group_by(DecisionFact.policy_version, DecisionFact.segment)
    )
    for policy_version, segment, count in counted:
        policy = known.get(policy_version)
        for threshold in [] if policy is None else _thresholds(policy, signal):
            flagged = keys.setdefault(threshold, Flagged(threshold.channel, threshold.control_type))
            flagged.evaluated[segment] += count
            holding.setdefault(threshold, set()).add(policy_version)
    for key, item in keys.items():
        item.evaluated_in = Evaluated(policies=frozenset(holding[key]))
    return keys


def rule_hits(
    session: Session,
    as_of: datetime,
    keys: Mapping[FlagKey, Flagged],
    known: Mapping[int, PolicyDocument],
) -> Flags:
    """What the rule versions in ``keys`` flagged by ``as_of``; fills their flagged counts."""
    wanted = {key for key in keys if isinstance(key, RuleKey)}
    flags: Flags = {}
    if not wanted:
        return flags
    hits = DecisionRuleHit
    statement = (
        select(hits.rule_id, hits.version, *_SHOWN)
        .join(DecisionFact, DecisionFact.decision_id == hits.decision_id)
        .where(DecisionFact.decided_at <= as_of, hits.rule_id.in_({key.rule_id for key in wanted}))
    )
    for row in session.execute(statement):
        key = RuleKey(row[0], row[1])
        if key in wanted:
            _record(flags, keys, key, row[2:], _default_channel(known, row[-1]))
    return flags


def threshold_hits(
    session: Session,
    as_of: datetime,
    keys: Mapping[FlagKey, Flagged],
    known: Mapping[int, PolicyDocument],
) -> Flags:
    """What the thresholds in ``keys`` flagged by ``as_of``; fills their flagged counts."""
    wanted = {key for key in keys if isinstance(key, ThresholdKey)}
    flags: Flags = {}
    if not wanted:
        return flags
    scores = DecisionSignalScore
    statement = (
        select(scores.signal, scores.score, *_SHOWN)
        .join(DecisionFact, DecisionFact.decision_id == scores.decision_id)
        .where(
            DecisionFact.decided_at <= as_of,
            scores.threshold_met.is_(True),
            scores.signal.in_({key.signal for key in wanted}),
        )
    )
    for row in session.execute(statement):
        name, score, shown = row[0], row[1], row[2:]
        policy_version: int = row[-1]
        for key in wanted:
            held = policy_version in keys[key].evaluated_in.policies
            if held and key.signal == name and score is not None and score >= key.at_least:
                _record(flags, keys, key, shown, _default_channel(known, policy_version))
    return flags
