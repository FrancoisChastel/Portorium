"""What an inspection starts from: the ``opened`` event.

When an inspection opens, it records what it was opened on and what was in force: the decision,
the versions of the finding taxonomy, the settings and the policy, the reasons of the officer view
to be checked one by one, the checklist of the decision's control type, and the findings signal
providers proposed with their answers, checked against the taxonomy. A proposal of a type the
taxonomy does not have is dropped, and so is any pre-filled value that does not fit; everything
dropped is recorded.

Pure: values in, values out.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from portorium.configuration.document import SettingsDocument
from portorium.decisions.reasons import Reason, RuleReason
from portorium.declarations.models import Declaration
from portorium.inspections.events import Opened
from portorium.inspections.state import Dropped, DropReason, Opening, Proposal
from portorium.inspections.values import field_value, paragraph_or_none
from portorium.outcomes.taxonomy import LINE_NO, FindingType, TaxonomyDocument
from portorium.plugins.client import PluginCall
from portorium.plugins.contract import ProposedFinding


@dataclass(frozen=True, slots=True)
class Versions:
    taxonomy: int
    settings: int
    policy: int


def reason_key(reason: Reason) -> str:
    """How a reason check names its reason: ``rule:R-1@2`` or ``signal:ml-scorer.p_fraud``."""
    if isinstance(reason, RuleReason):
        return f"rule:{reason.rule_id}@{reason.version}"
    return f"signal:{reason.signal}"


def checklist_of(settings: SettingsDocument, control_type: str) -> list[str]:
    configured = settings.control_types.get(control_type)
    return [] if configured is None else [item.id for item in configured.checklist]


def _line(
    kind: FindingType, proposed: ProposedFinding, lines: set[int]
) -> tuple[int | None, DropReason | None]:
    """The proposal's line, or why it was dropped."""
    if proposed.line_no is None:
        return None, None
    if not kind.is_line_level:
        return None, "not_line_level"
    if proposed.line_no not in lines:
        return None, "no_such_line"
    return proposed.line_no, None


def _prefill(kind: FindingType, proposed: ProposedFinding) -> Iterator[tuple[str, str | None]]:
    """Each pre-filled field with its canonical value, or ``None`` when it does not fit."""
    fields = {item.name: item for item in kind.fields if item.name != LINE_NO}
    for name, value in proposed.prefill.items():
        target = fields.get(name)
        if target is None:
            yield name, None
            continue
        try:
            yield name, field_value(target, value)
        except ValueError:
            yield name, None


def _checked(
    call: PluginCall, index: int, proposed: ProposedFinding, kind: FindingType, lines: set[int]
) -> tuple[Proposal, list[Dropped]]:
    def dropped(field: str, reason: DropReason) -> Dropped:
        return Dropped(
            plugin_id=call.plugin_id, index=index, type=proposed.type, field=field, reason=reason
        )

    line_no, line_problem = _line(kind, proposed, lines)
    losses = [] if line_problem is None else [dropped(LINE_NO, line_problem)]
    names = {item.name for item in kind.fields if item.name != LINE_NO}
    prefill: dict[str, str] = {}
    for name, value in _prefill(kind, proposed):
        if value is None:
            losses.append(dropped(name, "invalid_value" if name in names else "undeclared_field"))
        else:
            prefill[name] = value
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
        reasons=[reason_key(reason) for reason in on.reasons],
        checklist=checklist_of(settings, on.control_type),
        proposals=proposals,
        dropped=dropped,
    )
