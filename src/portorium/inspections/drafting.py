"""How each event that writes the draft changes it.

Each function takes the state and one event's payload and returns the new state, or raises when
the event does not fit the state: an identifier that does not exist or is taken, a correction
already resolved, a proposal already decided. The reducer calls them; it has checked that the
inspection is open and that the writer owns it.

Pure: values in, values out.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from portorium.errors import InvalidRequest
from portorium.inspections.events import (
    ChecklistTicked,
    CorrectionRecorded,
    CorrectionRemoved,
    CorrectionResolved,
    DetailsUpdated,
    FindingRemoved,
    FindingsAdded,
    FindingUpdated,
    ProposalConfirmed,
    ProposalRejected,
    ReasonChecked,
    TimeNoteAdded,
)
from portorium.inspections.state import (
    AutomaticSource,
    Correction,
    CorrectionSource,
    Finding,
    InspectionState,
    Proposal,
    TimeNote,
)
from portorium.outcomes.taxonomy import LINE_NO


def _refused(message: str) -> InvalidRequest:
    return InvalidRequest(message, details=[{"path": "event", "message": message}])


def _correction(state: InspectionState, correction_id: str) -> Correction:
    found = state.correction(correction_id)
    if found is None:
        raise _refused(f"The inspection has no correction {correction_id}.")
    return found


def _finding(state: InspectionState, finding_id: str) -> Finding:
    found = state.finding(finding_id)
    if found is None:
        raise _refused(f"The inspection has no finding {finding_id}.")
    return found


def _undecided(state: InspectionState, proposal_id: str) -> Proposal:
    found = state.proposal(proposal_id)
    if found is None:
        raise _refused(f"The inspection has no proposal {proposal_id}.")
    if found.status != "proposed":
        raise _refused(f"Proposal {proposal_id} is already {found.status}.")
    return found


def _with_findings(state: InspectionState, findings: Sequence[Finding]) -> list[Finding]:
    taken = {finding.id for finding in state.findings}
    for finding in findings:
        if finding.id in taken:
            raise _refused(f"Finding {finding.id} already exists.")
        taken.add(finding.id)
    return [*state.findings, *findings]


def _replaced[T: (Correction, Finding, Proposal)](items: Sequence[T], new: T) -> list[T]:
    return [new if item.id == new.id else item for item in items]


def time_note_added(
    state: InspectionState, payload: TimeNoteAdded, at: datetime
) -> InspectionState:
    note = TimeNote(note=payload.note, at=at)
    return state.model_copy(update={"time_notes": [*state.time_notes, note]})


def correction_recorded(state: InspectionState, payload: CorrectionRecorded) -> InspectionState:
    if state.correction(payload.correction_id) is not None:
        raise _refused(f"Correction {payload.correction_id} already exists.")
    if payload.path == "line.added" and payload.line_no in state.added_lines():
        raise _refused(f"Line {payload.line_no} has already been added.")
    recorded = payload.model_dump(exclude={"kind", "correction_id"})
    correction = Correction.model_validate({**recorded, "id": payload.correction_id})
    return state.model_copy(
        update={
            "corrections": [*state.corrections, correction],
            "corrections_made": state.corrections_made + 1,
        }
    )


def correction_resolved(state: InspectionState, payload: CorrectionResolved) -> InspectionState:
    correction = _correction(state, payload.correction_id)
    if correction.resolution is not None:
        raise _refused(f"Correction {correction.id} is already resolved.")
    created = [] if payload.finding is None else [payload.finding]
    resolved = correction.model_copy(update={"resolution": payload.resolution})
    return state.model_copy(
        update={
            "corrections": _replaced(state.corrections, resolved),
            "findings": _with_findings(state, created),
            "findings_made": state.findings_made + len(created),
        }
    )


def correction_removed(state: InspectionState, payload: CorrectionRemoved) -> InspectionState:
    correction = _correction(state, payload.correction_id)
    created = None if correction.resolution is None else correction.resolution.finding_id
    return state.model_copy(
        update={
            "corrections": [item for item in state.corrections if item.id != correction.id],
            "findings": [item for item in state.findings if item.id != created],
        }
    )


def proposal_confirmed(state: InspectionState, payload: ProposalConfirmed) -> InspectionState:
    proposal = _undecided(state, payload.proposal_id)
    confirmed = proposal.model_copy(
        update={"status": "confirmed", "finding_id": payload.finding.id}
    )
    return state.model_copy(
        update={
            "proposals": _replaced(state.proposals, confirmed),
            "findings": _with_findings(state, [payload.finding]),
            "findings_made": state.findings_made + 1,
        }
    )


def proposal_rejected(state: InspectionState, payload: ProposalRejected) -> InspectionState:
    proposal = _undecided(state, payload.proposal_id)
    rejected = proposal.model_copy(update={"status": "rejected", "rejection": payload.reason})
    return state.model_copy(update={"proposals": _replaced(state.proposals, rejected)})


def findings_added(state: InspectionState, payload: FindingsAdded) -> InspectionState:
    return state.model_copy(
        update={
            "findings": _with_findings(state, payload.findings),
            "findings_made": state.findings_made + len(payload.findings),
        }
    )


def _locked(finding: Finding) -> tuple[object, ...]:
    values = {name: finding.fields.get(name) for name in finding.locked if name != LINE_NO}
    line = finding.line_no if LINE_NO in finding.locked else None
    return finding.type, finding.provenance, finding.decision, finding.locked, values, line


def finding_updated(state: InspectionState, payload: FindingUpdated) -> InspectionState:
    current = _finding(state, payload.finding.id)
    if _locked(current) != _locked(payload.finding):
        raise _refused(f"Finding {current.id} keeps its type, its source and what it filled in.")
    return state.model_copy(update={"findings": _replaced(state.findings, payload.finding)})


def _undone(state: InspectionState, finding: Finding) -> dict[str, object]:
    """What withdrawing ``finding`` reopens: the correction or the proposal it came from."""
    source = finding.provenance
    if isinstance(source, CorrectionSource):
        correction = _correction(state, source.correction_id)
        reopened = correction.model_copy(update={"resolution": None})
        return {"corrections": _replaced(state.corrections, reopened)}
    if isinstance(source, AutomaticSource):
        proposal = state.proposal(source.proposal_id)
        if proposal is not None:
            undecided = proposal.model_copy(update={"status": "proposed", "finding_id": None})
            return {"proposals": _replaced(state.proposals, undecided)}
    return {}


def finding_removed(state: InspectionState, payload: FindingRemoved) -> InspectionState:
    finding = _finding(state, payload.finding_id)
    remaining = [item for item in state.findings if item.id != finding.id]
    return state.model_copy(update={"findings": remaining, **_undone(state, finding)})


def reason_checked(state: InspectionState, payload: ReasonChecked) -> InspectionState:
    if payload.reason not in {check.reason for check in state.reason_checks}:
        raise _refused(f"The decision has no reason '{payload.reason}'.")
    checks = [
        check.model_copy(update={"answer": payload.answer})
        if check.reason == payload.reason
        else check
        for check in state.reason_checks
    ]
    return state.model_copy(update={"reason_checks": checks})


def checklist_ticked(state: InspectionState, payload: ChecklistTicked) -> InspectionState:
    if payload.item not in {tick.item for tick in state.checklist}:
        raise _refused(f"The checklist has no item '{payload.item}'.")
    ticks = [
        tick.model_copy(update={"ticked": payload.ticked}) if tick.item == payload.item else tick
        for tick in state.checklist
    ]
    return state.model_copy(update={"checklist": ticks})


def details_updated(state: InspectionState, payload: DetailsUpdated) -> InspectionState:
    changes = payload.changes
    given = {name: getattr(changes, name) for name in changes.model_fields_set}
    return state.model_copy(update={"details": state.details.model_copy(update=given)})
