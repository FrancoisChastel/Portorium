"""What an officer sends to write a draft, and the event the server makes of it.

A client sends an event of one of the kinds below. The server completes it before storing it:
it gives corrections and findings their identifiers, reads the declared value of a correction
from the declaration and ranks its candidates, and builds and checks every finding against the
taxonomy in force when the inspection opened. Lifecycle events (opening, taking over, pausing,
resuming, pending) have their own routes and are not sent here.

Pure: values in, values out.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from portorium.configuration.document import SettingsDocument
from portorium.decisions.policy import PolicyDocument
from portorium.declarations.models import MAX_LINE_ITEMS, Declaration
from portorium.errors import InvalidRequest
from portorium.inspections import details as checked_details
from portorium.inspections.corrections import (
    Change,
    candidates_for_correction,
    declared_value,
    found_value,
)
from portorium.inspections.events import (
    ChecklistTicked,
    CorrectionRecorded,
    CorrectionRemoved,
    FindingRemoved,
    FindingsAdded,
    FindingUpdated,
    OutcomeDeclared,
    Payload,
    ProposalConfirmed,
    ProposalRejected,
    ProposalReopened,
    ReasonChecked,
    TimeNoteAdded,
)
from portorium.inspections.findings import Draft, Source, build_finding, updated_finding
from portorium.inspections.resolutions import resolved
from portorium.inspections.state import (
    Answer,
    AutomaticSource,
    DeclaredOutcome,
    Details,
    InspectionState,
    ItemId,
    OfficerSource,
    ResolutionKind,
    TextToFindingSource,
)
from portorium.inspections.values import Code, FieldInput, Justification, Note
from portorium.outcomes.taxonomy import (
    CorrectablePath,
    FieldName,
    Severity,
    TaxonomyDocument,
    TypeCode,
)
from portorium.plugins.suggest import MAX_CANDIDATES

MAX_FIELDS = 40
MAX_BULK = 50
LineNo = Annotated[int, Field(ge=1, le=MAX_LINE_ITEMS)]


@dataclass(frozen=True, slots=True)
class Context:
    """What was in force when the inspection opened, and what it was opened on."""

    snapshot: Declaration
    taxonomy: TaxonomyDocument
    settings: SettingsDocument
    policy: PolicyDocument


class _Command(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class _FindingForm(_Command):
    """What the officer fills in on a finding."""

    fields: dict[FieldName, FieldInput] = Field(default_factory=dict, max_length=MAX_FIELDS)
    left_for_risk_office: list[FieldName] = Field(default_factory=list, max_length=MAX_FIELDS)
    severity: Severity | None = None

    def draft(self, line_no: int | None = None) -> Draft:
        return Draft(line_no, self.fields, self.left_for_risk_office, self.severity)


class AddTimeNote(_Command):
    kind: Literal["time_note_added"]
    note: Note


class RecordCorrection(_Command):
    kind: Literal["correction_recorded"]
    path: CorrectablePath
    line_no: LineNo | None = None
    found: Annotated[str, StringConstraints(max_length=2000)] | None = None
    """As text: ``"15000"`` for a value, ``"64041990"`` for an HS code."""
    justification: Justification | None = None
    """Required to remove a line, and only then."""


class ResolveCorrection(_FindingForm):
    kind: Literal["correction_resolved"]
    correction_id: ItemId
    resolution: ResolutionKind
    type: TypeCode | None = None
    justification: Justification | None = None
    """Required for an administrative correction, and only then."""


class RemoveCorrection(_Command):
    kind: Literal["correction_removed"]
    correction_id: ItemId


class ConfirmProposal(_FindingForm):
    kind: Literal["proposal_confirmed"]
    proposal_id: ItemId


class RejectProposal(_Command):
    kind: Literal["proposal_rejected"]
    proposal_id: ItemId
    reason: Note


class ReopenProposal(_Command):
    kind: Literal["proposal_reopened"]
    proposal_id: ItemId


class CandidateUsed(_Command):
    """The candidate of a suggestion a finding is drafted from."""

    suggestion_id: ItemId
    candidate: int = Field(ge=0, lt=MAX_CANDIDATES)
    """Its position in the suggestion's ``candidates``, from 0."""


class NewFinding(_FindingForm):
    type: TypeCode
    line_no: LineNo | None = None
    suggestion: CandidateUsed | None = None
    """Set when the officer uses a suggested candidate: its type, line and pre-fills."""


class AddFindings(_Command):
    kind: Literal["findings_added"]
    findings: list[NewFinding] = Field(min_length=1, max_length=MAX_BULK)


class UpdateFinding(_FindingForm):
    """The finding as the officer now fills it in; what its source filled in stays."""

    kind: Literal["finding_updated"]
    finding_id: ItemId
    line_no: LineNo | None = None


class RemoveFinding(_Command):
    kind: Literal["finding_removed"]
    finding_id: ItemId


class CheckReason(_Command):
    kind: Literal["reason_checked"]
    reason: Annotated[str, StringConstraints(max_length=200)]
    answer: Answer | None


class TickChecklist(_Command):
    kind: Literal["checklist_ticked"]
    item: Code
    ticked: bool


class DeclareOutcome(_Command):
    """Record the result as inconclusive or not performed, with a reason and a note; ``null``
    lets the findings give the result again."""

    kind: Literal["outcome_declared"]
    outcome: DeclaredOutcome | None


class UpdateDetails(Details):
    """Only the details given change; give ``null`` to clear one."""

    kind: Literal["details_updated"]


Command = Annotated[
    AddTimeNote
    | RecordCorrection
    | ResolveCorrection
    | RemoveCorrection
    | ConfirmProposal
    | RejectProposal
    | ReopenProposal
    | AddFindings
    | UpdateFinding
    | RemoveFinding
    | CheckReason
    | TickChecklist
    | DeclareOutcome
    | UpdateDetails,
    Field(discriminator="kind"),
]


def _refused(message: str) -> InvalidRequest:
    return InvalidRequest(message, details=[{"path": "event", "message": message}])


def _next_finding(state: InspectionState, offset: int = 0) -> str:
    return f"F{state.findings_made + 1 + offset}"


def _correction(state: InspectionState, command: RecordCorrection, context: Context) -> Payload:
    removing = command.path == "line.removed"
    if removing and command.justification is None:
        raise _refused("Removing a declared line needs a written justification.")
    if not removing and command.justification is not None:
        raise _refused("Only the removal of a line takes a justification.")
    change = Change(command.path, command.line_no, command.found)
    return CorrectionRecorded(
        correction_id=f"C{state.corrections_made + 1}",
        path=command.path,
        line_no=command.line_no,
        declared=declared_value(context.snapshot, change),
        found=found_value(change),
        justification=command.justification,
        candidates=candidates_for_correction(context.snapshot, change, context.taxonomy),
    )


def _confirm(state: InspectionState, command: ConfirmProposal, context: Context) -> Payload:
    proposal = state.proposal(command.proposal_id)
    if proposal is None:
        raise _refused(f"The inspection has no proposal {command.proposal_id}.")
    source = Source(
        provenance=AutomaticSource(
            proposal_id=proposal.id,
            plugin_id=proposal.plugin_id,
            plugin_version=proposal.plugin_version,
            model_version=proposal.model_version,
        ),
        decision="confirmed",
        line_no=proposal.line_no,
        values=proposal.prefill,
    )
    finding = build_finding(
        context.taxonomy, _next_finding(state), proposal.type, command.draft(), source
    )
    return ProposalConfirmed(proposal_id=proposal.id, finding=finding)


def _source(state: InspectionState, item: NewFinding) -> Source:
    """The officer's own finding, or the candidate it uses, whose pre-fills are locked."""
    used = item.suggestion
    if used is None:
        return Source(provenance=OfficerSource(), decision="added")
    suggestion = state.suggestion(used.suggestion_id)
    if suggestion is None or used.candidate >= len(suggestion.candidates):
        raise _refused(
            f"The inspection has no candidate {used.candidate} of suggestion {used.suggestion_id}."
        )
    candidate = suggestion.candidates[used.candidate]
    if candidate.type != item.type:
        raise _refused(f"That candidate proposed {candidate.type}; add another type as your own.")
    return Source(
        provenance=TextToFindingSource(suggestion_id=suggestion.id, candidate=used.candidate),
        decision="confirmed",
        line_no=candidate.line_no,
        values=candidate.prefill,
    )


def _add(state: InspectionState, command: AddFindings, context: Context) -> Payload:
    findings = [
        build_finding(
            context.taxonomy,
            _next_finding(state, n),
            item.type,
            item.draft(item.line_no),
            _source(state, item),
        )
        for n, item in enumerate(command.findings)
    ]
    return FindingsAdded(findings=findings)


def _update(state: InspectionState, command: UpdateFinding, context: Context) -> Payload:
    finding = state.finding(command.finding_id)
    if finding is None:
        raise _refused(f"The inspection has no finding {command.finding_id}.")
    draft = command.draft(command.line_no)
    return FindingUpdated(finding=updated_finding(context.taxonomy, finding, draft))


_Decide = Callable[[InspectionState, Any, Context], Payload]
_DECIDE: dict[str, _Decide] = {
    "time_note_added": lambda state, command, context: TimeNoteAdded(note=command.note),
    "correction_recorded": _correction,
    "correction_resolved": lambda state, command, context: resolved(
        state, command, context.taxonomy, _next_finding(state)
    ),
    "correction_removed": lambda state, command, context: CorrectionRemoved(
        correction_id=command.correction_id
    ),
    "proposal_confirmed": _confirm,
    "proposal_rejected": lambda state, command, context: ProposalRejected(
        proposal_id=command.proposal_id, reason=command.reason
    ),
    "proposal_reopened": lambda state, command, context: ProposalReopened(
        proposal_id=command.proposal_id
    ),
    "findings_added": _add,
    "finding_updated": _update,
    "finding_removed": lambda state, command, context: FindingRemoved(
        finding_id=command.finding_id
    ),
    "reason_checked": lambda state, command, context: ReasonChecked(
        reason=command.reason, answer=command.answer
    ),
    "checklist_ticked": lambda state, command, context: ChecklistTicked(
        item=command.item, ticked=command.ticked
    ),
    "details_updated": lambda state, command, context: checked_details.updated(
        state, command, context
    ),
    "outcome_declared": lambda state, command, context: OutcomeDeclared(outcome=command.outcome),
}


def decide(state: InspectionState, command: Command, context: Context) -> Payload:
    """The event to store for ``command``. Raises ``InvalidRequest`` when the command does not
    fit the declaration or the taxonomy; whether it fits the state is the reducer's to say."""
    return _DECIDE[command.kind](state, command, context)
