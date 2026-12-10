"""Derive a decision's index rows from what the decision stores.

The index is a set of narrow, append-only tables that statistics can query without opening the
JSON of every decision. Every row follows from the stored decision and its policy's signal
thresholds, through ``index_rows`` alone: the live writer, verification, ``portorium index
backfill`` and (through a frozen copy) the backfill in migration 0004 all use it.

The derivation is versioned. A fact records the ``index_version`` it was derived with, and
verification derives it again with that version, so a later change to the derivation adds a
version instead of turning every earlier decision into a mismatch.

- Version 1: the rows of 0.1 (migration 0004).
- Version 2 adds ``standing_since_version`` to the fact: the version the control of a decision held
  at its standing stands since (ADR 0015), ``None`` without a standing. Version 1 leaves it empty.

This module is pure: no database, no clock, no state.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict

from portorium.canonical import digest
from portorium.decisions.policy import SignalThreshold

INDEX_VERSION = 2
"""The derivation new index rows follow."""
_STANDING_SINCE = 2
"""The first index version that records a decision's standing."""


class StoredDecision(Protocol):
    """The columns of a stored decision that its index rows are derived from."""

    @property
    def id(self) -> str: ...
    @property
    def declaration_id(self) -> str: ...
    @property
    def declaration_version(self) -> int: ...
    @property
    def decided_at(self) -> datetime: ...
    @property
    def policy_version(self) -> int: ...
    @property
    def result(self) -> dict[str, Any]: ...
    @property
    def evaluated_rules(self) -> list[dict[str, Any]]: ...
    @property
    def plugin_calls(self) -> list[dict[str, Any]]: ...


class _Read(BaseModel):
    """Only what the derivation uses: other keys are ignored, types are not coerced."""

    model_config = ConfigDict(frozen=True, extra="ignore", strict=True)


class _Outcome(_Read):
    channel: str
    control_type: str


class _Basis(_Read):
    layer: str


class _Draw(_Read):
    segment: str
    rate: float
    selected: bool


class _Hit(_Read):
    rule_id: str
    version: int
    channel: str
    control_type: str
    mandatory: bool


class _Standing(_Read):
    since_version: int


class _Result(_Read):
    outcome: _Outcome
    baseline: _Outcome
    basis: _Basis
    random: _Draw
    rule_hits: list[_Hit]
    signals: dict[str, float]
    unavailable_signals: list[str]
    standing: _Standing | None = None


class _Call(_Read):
    plugin_id: str
    status: str


class _RuleReference(_Read):
    rule_id: str
    version: int


@dataclass(frozen=True, slots=True)
class RuleSetRow:
    """A set of rule versions evaluated together, keyed by the hash of its sorted members."""

    id: str
    rules: list[dict[str, Any]]


@dataclass(frozen=True, slots=True)
class FactRow:
    decision_id: str
    declaration_id: str
    declaration_version: int
    decided_at: datetime
    policy_version: int
    rule_set_id: str
    segment: str
    rate: float
    selected: bool
    baseline_channel: str
    baseline_control_type: str
    channel: str
    control_type: str
    basis_layer: str
    index_version: int
    standing_since_version: int | None = None
    """Since index version 2: the version a standing holds the control since (ADR 0015)."""


@dataclass(frozen=True, slots=True)
class RuleHitRow:
    decision_id: str
    rule_id: str
    version: int
    channel: str
    control_type: str
    mandatory: bool


@dataclass(frozen=True, slots=True)
class SignalScoreRow:
    """A score received, a signal the policy expected and did not get, or a plugin call that
    gave neither. ``position`` orders a decision's rows by plugin, then signal."""

    decision_id: str
    position: int
    plugin_id: str
    signal: str | None
    score: float | None
    call_status: str | None
    """The status of the plugin's call; ``None`` when the plugin was not called at all."""
    threshold_met: bool
    """The score meets at least one of the policy's thresholds on this signal, whichever."""


@dataclass(frozen=True, slots=True)
class IndexRows:
    rule_set: RuleSetRow
    fact: FactRow
    rule_hits: tuple[RuleHitRow, ...]
    signal_scores: tuple[SignalScoreRow, ...]


def rule_set_of(evaluated_rules: Sequence[Mapping[str, Any]]) -> RuleSetRow:
    references = [_RuleReference.model_validate(item) for item in evaluated_rules]
    members = sorted({(item.rule_id, item.version) for item in references})
    rules = [{"rule_id": rule_id, "version": version} for rule_id, version in members]
    return RuleSetRow(id=digest(rules), rules=rules)


def _fact(decision: StoredDecision, result: _Result, rule_set_id: str, version: int) -> FactRow:
    """The fact by index version ``version``: 1 records no standing."""
    standing = result.standing if version >= _STANDING_SINCE else None
    return FactRow(
        decision_id=decision.id,
        declaration_id=decision.declaration_id,
        declaration_version=decision.declaration_version,
        decided_at=decision.decided_at,
        policy_version=decision.policy_version,
        rule_set_id=rule_set_id,
        segment=result.random.segment,
        rate=result.random.rate,
        selected=result.random.selected,
        baseline_channel=result.baseline.channel,
        baseline_control_type=result.baseline.control_type,
        channel=result.outcome.channel,
        control_type=result.outcome.control_type,
        basis_layer=result.basis.layer,
        index_version=version,
        standing_since_version=None if standing is None else standing.since_version,
    )


def _plugin_of(signal: str) -> str:
    """``ml-scorer.p_fraud`` comes from ``ml-scorer``; a plugin id never contains a dot."""
    return signal.split(".", 1)[0]


def _signal_scores(
    decision_id: str,
    result: _Result,
    calls: Sequence[_Call],
    thresholds: Sequence[SignalThreshold],
) -> tuple[SignalScoreRow, ...]:
    status = {call.plugin_id: call.status for call in calls}
    names = sorted(result.signals.keys() | set(result.unavailable_signals))
    entries: list[tuple[str, str | None]] = [(_plugin_of(name), name) for name in names]
    named = {plugin_id for plugin_id, _ in entries}
    entries += [(call.plugin_id, None) for call in calls if call.plugin_id not in named]
    entries.sort(key=lambda entry: (entry[0], entry[1] or ""))
    return tuple(
        SignalScoreRow(
            decision_id=decision_id,
            position=position,
            plugin_id=plugin_id,
            signal=signal,
            score=None if signal is None else result.signals.get(signal),
            call_status=status.get(plugin_id),
            threshold_met=any(
                threshold.signal == signal and threshold.met_by(result.signals)
                for threshold in thresholds
            ),
        )
        for position, (plugin_id, signal) in enumerate(entries)
    )


def _rows(
    decision: StoredDecision, thresholds: Sequence[SignalThreshold], version: int
) -> IndexRows:
    result = _Result.model_validate(decision.result)
    calls = [_Call.model_validate(call) for call in decision.plugin_calls]
    rule_set = rule_set_of(decision.evaluated_rules)
    hits = sorted(result.rule_hits, key=lambda hit: (hit.rule_id, hit.version))
    return IndexRows(
        rule_set=rule_set,
        fact=_fact(decision, result, rule_set.id, version),
        rule_hits=tuple(
            RuleHitRow(
                decision_id=decision.id,
                rule_id=hit.rule_id,
                version=hit.version,
                channel=hit.channel,
                control_type=hit.control_type,
                mandatory=hit.mandatory,
            )
            for hit in hits
        ),
        signal_scores=_signal_scores(decision.id, result, calls, thresholds),
    )


def _rows_v1(decision: StoredDecision, thresholds: Sequence[SignalThreshold]) -> IndexRows:
    return _rows(decision, thresholds, 1)


def _rows_v2(decision: StoredDecision, thresholds: Sequence[SignalThreshold]) -> IndexRows:
    return _rows(decision, thresholds, 2)


Derivation = Callable[[StoredDecision, Sequence[SignalThreshold]], IndexRows]
DERIVATIONS: dict[int, Derivation] = {1: _rows_v1, 2: _rows_v2}


def index_rows(
    decision: StoredDecision, thresholds: Sequence[SignalThreshold], version: int | None = None
) -> IndexRows:
    """Every index row of ``decision``, by the derivation ``version`` (by default the current
    one; an unknown version is derived by the current one, whose rows then name it).
    ``thresholds`` are those of the policy version the decision was taken under.

    Raises ``pydantic.ValidationError`` when the stored decision cannot be read."""
    chosen = INDEX_VERSION if version is None else version
    derive = DERIVATIONS.get(chosen, DERIVATIONS[INDEX_VERSION])
    return derive(decision, thresholds)
