"""What an inspection starts from: the ``opened`` event.

When an inspection opens, it records what it was opened on and what was in force: the decision,
the versions of the finding taxonomy, the settings and the policy, the reasons of the officer view
to be checked one by one (its rules and signals: a standing names nothing to check on the goods),
the checklist of the decision's control type, and the findings signal
providers proposed with their answers, checked against the taxonomy. A proposal of a type the
taxonomy does not have is dropped, and so is any pre-filled value that does not fit; everything
dropped is recorded.

Pure: values in, values out.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from portorium.configuration.document import SettingsDocument
from portorium.decisions.reasons import Reason, RuleReason, StandingReason
from portorium.declarations.models import Declaration
from portorium.inspections.events import Opened
from portorium.inspections.fitting import fitted_line, fitted_prefill
from portorium.inspections.state import Dropped, DropReason, Opening, Proposal
from portorium.inspections.values import paragraph_or_none
from portorium.outcomes.taxonomy import LINE_NO, FindingType, TaxonomyDocument
from portorium.plugins.client import PluginCall
from portorium.plugins.contract import ProposedFinding


@dataclass(frozen=True, slots=True)
class Versions:
    taxonomy: int
    settings: int
    policy: int


def reason_key(reason: Reason) -> str:
    """How a reason check names its reason: ``rule:R-1@2`` or ``signal:ml-scorer.p_fraud``; and
    a standing, which is not checked, ``standing:1``."""
    if isinstance(reason, RuleReason):
        return f"rule:{reason.rule_id}@{reason.version}"
    if isinstance(reason, StandingReason):
        return f"standing:{reason.since_version}"
    return f"signal:{reason.signal}"


def checkable(reasons: Sequence[Reason]) -> list[Reason]:
    """The reasons an officer answers one by one: every one but a standing."""
    return [reason for reason in reasons if not isinstance(reason, StandingReason)]


def checklist_of(settings: SettingsDocument, control_type: str) -> list[str]:
    configured = settings.control_types.get(control_type)
    return [] if configured is None else [item.id for item in configured.checklist]


def _checked(
    call: PluginCall, index: int, proposed: ProposedFinding, kind: FindingType, lines: set[int]
) -> tuple[Proposal, list[Dropped]]:
    def dropped(field: str, reason: DropReason) -> Dropped:
        return Dropped(
            plugin_id=call.plugin_id, index=index, type=proposed.type, field=field, reason=reason
        )

    line_no, line_problem = fitted_line(kind, proposed.line_no, lines)
    losses = [] if line_problem is None else [dropped(LINE_NO, line_problem)]
    prefill, lost = fitted_prefill(kind, proposed.prefill)
    losses.extend(dropped(name, reason) for name, reason in lost)
    rationale = paragraph_or_none(proposed.rationale) if proposed.rationale else ""
    if rationale is None:
        losses.append(dropped("rationale", "invalid_value"))
    proposal = Proposal(
        id="P0",
        plugin_id=call.plugin_id,
        plugin_version=call.plugin_version,
        model_version=call.model_version,
        type=kind.code,
        line_no=line_no,
        prefill=prefill,
        confidence=proposed.confidence,
        rationale=rationale or "",
    )
    return proposal, losses


def proposals_from(
    calls: Sequence[PluginCall], snapshot: Declaration, taxonomy: TaxonomyDocument
) -> tuple[list[Proposal], list[Dropped]]:
    """The proposals of the successful calls, in the order of the calls and of each answer,
    numbered ``P1``, ``P2``..., and what was dropped from them."""
    kinds = {kind.code: kind for kind in taxonomy.types}
    lines = {line.line_no for line in snapshot.line_items}
    proposals: list[Proposal] = []
    dropped: list[Dropped] = []
    for call in calls:
        if call.status != "ok":
            continue
        for index, proposed in enumerate(call.proposed_findings):
            kind = kinds.get(proposed.type)
            if kind is None:
                dropped.append(
                    Dropped(
                        plugin_id=call.plugin_id,
                        index=index,
                        type=proposed.type,
                        reason="unknown_type",
                    )
                )
                continue
            proposal, losses = _checked(call, index, proposed, kind, lines)
            proposals.append(proposal.model_copy(update={"id": f"P{len(proposals) + 1}"}))
            dropped.extend(losses)
    return proposals, dropped


@dataclass(frozen=True, slots=True)
class OpenedOn:
    """What an inspection is opened on: the latest version of the declaration, whose snapshot
    corrections are read against and whose plugins' proposals it copies, and the controlling
    decision, whose control type and reasons guide it."""

    decision_id: str
    snapshot: Declaration
    controlling_decision_id: str
    control_type: str
    reasons: Sequence[Reason]
    calls: Sequence[PluginCall]


def opened(
    on: OpenedOn,
    opening: Opening,
    taxonomy: TaxonomyDocument,
    settings: SettingsDocument,
    versions: Versions,
) -> Opened:
    proposals, dropped = proposals_from(on.calls, on.snapshot, taxonomy)
    return Opened(
        decision_id=on.decision_id,
        controlling_decision_id=on.controlling_decision_id,
        opening=opening,
        declaration_id=on.snapshot.declaration_id,
        declaration_version=on.snapshot.version,
        office=on.snapshot.office,
        control_type=on.control_type,
        taxonomy_version=versions.taxonomy,
        settings_version=versions.settings,
        policy_version=versions.policy,
        reasons=[reason_key(reason) for reason in checkable(on.reasons)],
        checklist=checklist_of(settings, on.control_type),
        proposals=proposals,
        dropped=dropped,
    )
