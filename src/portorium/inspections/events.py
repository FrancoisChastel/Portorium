"""The events of an inspection, with a typed payload for each kind.

An inspection's content is the fold of its events (``reducer``). Each event is stored with its
kind, its payload as JSON without the kind, who wrote it and when, and its place in the
inspection's hash chain (``chain``). The payload holds what the server established, not only
what the client sent: identifiers, the declared value of a correction and its candidates, the
finding a confirmation creates.

Pure: values in, values out.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from portorium.canonical import canonical_json
from portorium.inspections.chain import event_hash
from portorium.inspections.state import (
    Answer,
    Candidate,
    ChecklistTick,
    Correction,
    DeclaredOutcome,
    Details,
    Dropped,
    Finding,
    ItemId,
    Opening,
    PendingReason,
    Proposal,
    ReasonCheck,
    Resolution,
    Revises,
    SuggestedCandidate,
    Suggestion,
    SuggestionDrop,
)
from portorium.inspections.values import Code, Locale, Note, SuggestionText
from portorium.outcomes.taxonomy import CorrectablePath
from portorium.plugins.client import CallStatus
from portorium.plugins.suggest import FallbackReason, Source


class _Payload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    def stored(self) -> dict[str, Any]:
        """The payload as JSON, without its kind, which is stored beside it."""
        return self.model_dump(mode="json", exclude={"kind"})


class Opened(_Payload):
    """What the inspection was opened on, and what was in force then."""

    kind: Literal["opened"] = "opened"
    decision_id: str
    controlling_decision_id: str
    declaration_id: str
    declaration_version: int
    office: str
    control_type: str
    taxonomy_version: int
    settings_version: int
    policy_version: int
    opening: Opening
    reasons: list[str]
    """The reasons of the officer view of the decision, to be checked one by one."""
    checklist: list[Code]
    proposals: list[Proposal]
    dropped: list[Dropped]
    revision: int = Field(default=1, ge=1)
    """Above 1 when a newer controlled version is inspected after a signed report."""
    revises: Revises | None = None
    """The report that revision supersedes."""


class SeededDraft(BaseModel):
    """The draft a revision starts from: the folded draft of the report it corrects."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    corrections: list[Correction]
    findings: list[Finding]
    proposals: list[Proposal]
    dropped: list[Dropped]
    suggestions: list[Suggestion] = Field(default_factory=list)
    """Absent from a report signed before text to finding existed."""
    reason_checks: list[ReasonCheck]
    checklist: list[ChecklistTick]
    details: Details
    outcome: DeclaredOutcome | None
    corrections_made: int
    findings_made: int


class OpenedAsRevision(_Payload):
    """A new draft of a signed inspection: what the report it corrects was of, its draft, and
    which report it corrects. Opened on the same decisions and versions in force."""

    kind: Literal["opened_as_revision"] = "opened_as_revision"
    decision_id: str
    controlling_decision_id: str
    declaration_id: str
    declaration_version: int
    office: str
    control_type: str
    taxonomy_version: int
    settings_version: int
    policy_version: int
    opening: Opening
    revision: int = Field(ge=2)
    revises: Revises
    draft: SeededDraft


class Signed(_Payload):
    """The last event of an inspection: the owner signed it into this report."""

    kind: Literal["signed"] = "signed"
    report_id: str
    revision: int


class TakenOver(_Payload):
    """The writer of this event becomes the owner."""

    kind: Literal["taken_over"] = "taken_over"
    reason: Note


class Paused(_Payload):
    kind: Literal["paused"] = "paused"


class Resumed(_Payload):
    kind: Literal["resumed"] = "resumed"


class PendingEntered(_Payload):
    kind: Literal["pending_entered"] = "pending_entered"
    reason: PendingReason
    note: Note | None = None
    expected_on: date


class PendingLeft(_Payload):
    kind: Literal["pending_left"] = "pending_left"


class TimeNoteAdded(_Payload):
    kind: Literal["time_note_added"] = "time_note_added"
    note: Note


class CorrectionRecorded(_Payload):
    kind: Literal["correction_recorded"] = "correction_recorded"
    correction_id: ItemId
    path: CorrectablePath
    line_no: int | None = None
    declared: str | None = None
    """Read from the declaration, never taken from the client."""
    found: str | None = None
    justification: str | None = None
    candidates: list[Candidate]


class CorrectionResolved(_Payload):
    kind: Literal["correction_resolved"] = "correction_resolved"
    correction_id: ItemId
    resolution: Resolution
    finding: Finding | None = None
    """The finding it creates, unless it is an administrative correction."""


class CorrectionRemoved(_Payload):
    """The correction is withdrawn, with the finding it created."""

    kind: Literal["correction_removed"] = "correction_removed"
    correction_id: ItemId


class ProposalConfirmed(_Payload):
    kind: Literal["proposal_confirmed"] = "proposal_confirmed"
    proposal_id: ItemId
    finding: Finding


class ProposalRejected(_Payload):
    kind: Literal["proposal_rejected"] = "proposal_rejected"
    proposal_id: ItemId
    reason: Note


class ProposalReopened(_Payload):
    """A rejected proposal is undecided again."""

    kind: Literal["proposal_reopened"] = "proposal_reopened"
    proposal_id: ItemId


class SuggestionRecorded(_Payload):
    """One exchange with the text-to-finding plugin, recorded by the core whatever its outcome:
    the officer's text, the plugin and model that answered, and the candidates the findings list
    accepted, with what it did not."""

    kind: Literal["suggestion_recorded"] = "suggestion_recorded"
    suggestion_id: ItemId
    text: SuggestionText
    locale: Locale
    plugin_id: str
    plugin_version: str
    source: Source | None = None
    model_version: str | None = None
    fallback_reason: FallbackReason | None = None
    fallback_detail: str | None = None
    """The plugin's own reason when the contract does not know it (``fallback_reason: other``)."""
    status: CallStatus
    duration_ms: int = Field(ge=0)
    error: str | None = None
    candidates: list[SuggestedCandidate]
    dropped: list[SuggestionDrop]


class FindingsAdded(_Payload):
    kind: Literal["findings_added"] = "findings_added"
    findings: list[Finding] = Field(min_length=1)


class FindingUpdated(_Payload):
    """The finding as it now is; what came from its source cannot change."""

    kind: Literal["finding_updated"] = "finding_updated"
    finding: Finding


class FindingRemoved(_Payload):
    """The finding is withdrawn; what proposed it, if anything, is undecided again."""

    kind: Literal["finding_removed"] = "finding_removed"
    finding_id: ItemId


class ReasonChecked(_Payload):
    kind: Literal["reason_checked"] = "reason_checked"
    reason: str
    answer: Answer | None


class ChecklistTicked(_Payload):
    kind: Literal["checklist_ticked"] = "checklist_ticked"
    item: Code
    ticked: bool


class OutcomeDeclared(_Payload):
    """The officer chooses the result (inconclusive, not performed), or ``null`` lets the
    findings give it again."""

    kind: Literal["outcome_declared"] = "outcome_declared"
    outcome: DeclaredOutcome | None


class DetailsUpdated(_Payload):
    """The details given; those not given are unchanged."""

    kind: Literal["details_updated"] = "details_updated"
    changes: Details

    def stored(self) -> dict[str, Any]:
        return {"changes": self.changes.model_dump(mode="json", exclude_unset=True)}


Payload = Annotated[
    Opened
    | OpenedAsRevision
    | Signed
    | TakenOver
    | Paused
    | Resumed
    | PendingEntered
    | PendingLeft
    | TimeNoteAdded
    | CorrectionRecorded
    | CorrectionResolved
    | CorrectionRemoved
    | ProposalConfirmed
    | ProposalRejected
    | ProposalReopened
    | SuggestionRecorded
    | FindingsAdded
    | FindingUpdated
    | FindingRemoved
    | ReasonChecked
    | ChecklistTicked
    | OutcomeDeclared
    | DetailsUpdated,
    Field(discriminator="kind"),
]
_PAYLOAD: TypeAdapter[Payload] = TypeAdapter(Payload)

LIFECYCLE_KINDS = frozenset(
    {
        "opened",
        "opened_as_revision",
        "taken_over",
        "paused",
        "resumed",
        "pending_entered",
        "pending_left",
        "signed",
    }
)
"""Written by the server through their own routes, never sent as an event by a client."""


def parse_payload(kind: str, stored: dict[str, Any]) -> Payload:
    """The typed payload of a stored event. Raises ``pydantic.ValidationError``."""
    return _PAYLOAD.validate_python({**stored, "kind": kind})


@dataclass(frozen=True, slots=True)
class Event:
    inspection_id: str
    sequence: int
    """1 for the event that opened the inspection."""
    payload: Payload
    actor: str
    at: datetime
    previous_hash: str
    hash: str

    @property
    def kind(self) -> str:
        return self.payload.kind


def stored_payload(payload: Payload) -> dict[str, Any]:
    """The payload exactly as it is stored and hashed."""
    loaded: dict[str, Any] = json.loads(canonical_json(payload.stored()))
    return loaded


def seal(
    inspection_id: str,
    sequence: int,
    payload: Payload,
    actor: str,
    at: datetime,
    previous_hash: str,
) -> Event:
    """The event at ``sequence`` of the inspection's chain, with its hash."""
    digest = event_hash(
        inspection_id, sequence, payload.kind, stored_payload(payload), actor, at, previous_hash
    )
    return Event(inspection_id, sequence, payload, actor, at, previous_hash, digest)
