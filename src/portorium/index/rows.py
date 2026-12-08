"""Derive a decision's index rows from what the decision stores.

The index is a set of narrow, append-only tables that statistics can query without opening the
JSON of every decision. Every row follows from the stored decision and its policy's signal
thresholds, through ``index_rows`` alone: the live writer, verification and (through a frozen copy)
the backfill in migration 0004 all use it.

This module is pure: no database, no clock, no state.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from portorium.audit.service import digest
from portorium.decisions.engine import DecisionResult
from portorium.decisions.policy import SignalThreshold
from portorium.plugins.client import PluginCall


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


@dataclass(frozen=True, slots=True)
class IndexRows:
    rule_set: RuleSetRow
    fact: FactRow
    rule_hits: tuple[RuleHitRow, ...]
    signal_scores: tuple[SignalScoreRow, ...]


def rule_set_of(evaluated_rules: Sequence[Mapping[str, Any]]) -> RuleSetRow:
    members = sorted({(item["rule_id"], item["version"]) for item in evaluated_rules})
    rules = [{"rule_id": rule_id, "version": version} for rule_id, version in members]
    return RuleSetRow(id=digest(rules), rules=rules)


def _fact(decision: StoredDecision, result: DecisionResult, rule_set_id: str) -> FactRow:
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
    )


def _plugin_of(signal: str) -> str:
    """``ml-scorer.p_fraud`` comes from ``ml-scorer``; a plugin id never contains a dot."""
    return signal.split(".", 1)[0]


def _signal_scores(
    decision_id: str,
    result: DecisionResult,
    calls: Sequence[PluginCall],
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


def index_rows(decision: StoredDecision, thresholds: Sequence[SignalThreshold]) -> IndexRows:
    """Every index row of ``decision``. ``thresholds`` are those of the policy version the
    decision was taken under."""
    result = DecisionResult.model_validate(decision.result)
    calls = [PluginCall.model_validate(call) for call in decision.plugin_calls]
    rule_set = rule_set_of(decision.evaluated_rules)
    hits = sorted(result.rule_hits, key=lambda hit: (hit.rule_id, hit.version))
    return IndexRows(
        rule_set=rule_set,
        fact=_fact(decision, result, rule_set.id),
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
