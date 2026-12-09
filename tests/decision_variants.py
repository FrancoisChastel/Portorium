"""Stored decisions built straight from the engine, for the decision index tests.

``variants()`` covers every shape a decision's index rows can take: no rules and no plugins, rule
hits inside and outside the policy, a mandatory floor, scores at and below a threshold, failed
calls with and without an expected signal, a score no threshold uses, the random control group by
default rate and by segment, an amendment, and the same rule set evaluated in another order.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from portorium.decisions.engine import decide, hold
from portorium.decisions.orm import Decision
from portorium.decisions.policy import PolicyDocument
from portorium.decisions.policy_orm import PolicyVersion
from portorium.decisions.standing import Standing
from portorium.declarations.models import Declaration
from portorium.index.service import write_index
from portorium.plugins.client import CallStatus, PluginCall
from portorium.rules.models import EffectiveRule
from tests.factories import SEED, SEED_ID, comparison, declaration, policy_payload, rule
from tests.review_support import review_versions

DECIDED_AT = datetime(2026, 6, 15, 10, 0, tzinfo=UTC)

BASE_POLICY = 101
RANDOM_POLICY = 102
SEGMENTED_POLICY = 103
VARIANT_POLICIES: dict[int, dict[str, Any]] = {
    BASE_POLICY: policy_payload(),
    RANDOM_POLICY: policy_payload(
        random={"default_rate": 1.0, "channel": "orange", "control_type": "documentary"}
    ),
    SEGMENTED_POLICY: policy_payload(
        random={
            "default_rate": 0.0,
            "segment_by": ["office", "flow", "hs_chapter"],
            "rates": {"NBO:import:64": 1.0},
            "channel": "red",
            "control_type": "scanner",
        }
    ),
}
"""Policy documents by version. The versions do not collide with those of the golden snapshot."""

FOOTWEAR = comparison("hs.chapter", "equals", "64")
NEVER = comparison("hs.chapter", "equals", "01")


def call(plugin_id: str, status: CallStatus = "ok") -> PluginCall:
    failed = status != "ok"
    return PluginCall(
        plugin_id=plugin_id,
        plugin_version="1.0.0",
        status=status,
        duration_ms=12,
        model_version=None if failed else "m-1",
        error="The plugin failed." if failed else None,
    )


def stored_decision(
    decision_id: str,
    *,
    subject: Declaration | None = None,
    rules: Sequence[EffectiveRule] = (),
    signals: Mapping[str, float] | None = None,
    calls: Sequence[PluginCall] = (),
    policy_version: int = BASE_POLICY,
    decided_at: datetime = DECIDED_AT,
    standing: Standing | None = None,
) -> Decision:
    """A decision row as the service stores it, taken by the engine on these inputs and held at
    ``standing``."""
    subject = subject or declaration()
    document = PolicyDocument.model_validate(VARIANT_POLICIES[policy_version])
    result = hold(
        decide(subject, rules, signals or {}, document, SEED, SEED_ID), standing, document
    )
    return Decision(
        id=decision_id,
        declaration_id=subject.declaration_id,
        declaration_version=subject.version,
        declaration=subject.model_dump(mode="json"),
        policy_version=policy_version,
        channel=result.outcome.channel,
        control_type=result.outcome.control_type,
        baseline_channel=result.baseline.channel,
        baseline_control_type=result.baseline.control_type,
        result=result.model_dump(mode="json"),
        evaluated_rules=[{"rule_id": item.rule_id, "version": item.version} for item in rules],
        plugin_calls=[item.model_dump(mode="json") for item in calls],
        seed_id=SEED_ID,
        engine_version="0.1.0",
        decided_at=decided_at,
        requested_by="connector",
    )


def _id(number: int) -> str:
    return f"00000000-0000-0000-0000-{number:012d}"


def _subject(number: int, version: int) -> Declaration:
    return declaration(declaration_id=f"D-VAR-{number:04d}", version=version)


def _variant_inputs() -> list[dict[str, Any]]:
    scored = [call("ml-scorer")]
    floor = rule("R-FLOOR", FOOTWEAR, channel="orange", control_type="scanner", mandatory=True)
    signal_red = rule("R-RED", FOOTWEAR, channel="red", control_type="documentary", version=3)
    return [
        {"name": "default-without-plugins"},
        {"name": "rule-hit-with-mandatory-floor", "rules": [floor, rule("R-NEVER", NEVER)]},
        {"name": "rule-hit-outside-the-policy", "rules": [rule("R-PURPLE", FOOTWEAR, "purple")]},
        {"name": "score-at-a-threshold", "signals": {"ml-scorer.p_fraud": 0.4}, "calls": scored},
        {"name": "score-below-every-threshold", "signals": {"ml-scorer.p_fraud": 0.1}},
        {"name": "failed-call-for-an-expected-signal", "calls": [call("ml-scorer", "timeout")]},
        {
            "name": "failed-call-no-threshold-expects",
            "calls": [call("ml-scorer", "invalid_response"), call("geo-checker", "error")],
        },
        {
            "name": "score-no-threshold-uses",
            "signals": {"ml-scorer.p_fraud": 0.45, "value-outlier.low_value_per_kg": 0.9},
            "calls": [*scored, call("value-outlier")],
        },
        {"name": "random-selection", "policy_version": RANDOM_POLICY, "rules": [floor]},
        {"name": "random-selection-by-segment", "policy_version": SEGMENTED_POLICY},
        {"name": "amendment", "declaration_of": 2, "version": 2, "rules": [floor]},
        {"name": "same-rule-set-in-another-order", "rules": [rule("R-NEVER", NEVER), floor]},
        {"name": "red-rule-over-a-mandatory-floor", "rules": [signal_red, floor]},
    ]


def variants(apart: timedelta = timedelta(hours=1)) -> list[Decision]:
    """One stored decision per variant, ``apart`` from the previous one, each under its own
    declaration except the amendment, which is version 2 of the second variant's declaration."""
    decisions = []
    for number, inputs in enumerate(_variant_inputs(), start=1):
        signals = inputs.get("signals", {})
        subject = _subject(inputs.get("declaration_of", number), version=inputs.get("version", 1))
        decisions.append(
            stored_decision(
                _id(number),
                subject=subject,
                rules=inputs.get("rules", ()),
                signals=signals,
                calls=inputs.get("calls", [call("ml-scorer")] if signals else []),
                policy_version=inputs.get("policy_version", BASE_POLICY),
                decided_at=DECIDED_AT + apart * number,
            )
        )
    return decisions


VARIANT_NAMES = [inputs["name"] for inputs in _variant_inputs()]


def index_decisions(session: Session, decisions: Sequence[Decision]) -> None:
    """Store decisions with their index rows, as the service does, without audit entries."""
    for decision in decisions:
        session.add(decision)
        session.flush()
        document = PolicyDocument.model_validate(VARIANT_POLICIES[decision.policy_version])
        write_index(session, decision, document.signal_thresholds)
    session.commit()


def store_policies(session: Session) -> None:
    """The variants' policy versions, as rows, for code that reads a decision's policy. Each is
    stored as a draft, then approved by someone else and superseded."""
    drafts = [
        PolicyVersion(
            version=version,
            document=document,
            status="draft",
            created_by="admin-cy",
            created_at=DECIDED_AT,
        )
        for version, document in VARIANT_POLICIES.items()
    ]
    session.add_all(drafts)
    session.flush()
    review_versions(session, drafts, ["superseded"] * len(drafts))
    session.commit()
