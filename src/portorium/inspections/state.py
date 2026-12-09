"""The content of an inspection draft: what the fold of its events gives.

Every model is frozen. The reducer never changes a state; it returns a new one.
See ``docs/inspections.md``.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from portorium.inspections.values import (
    Code,
    Locale,
    Note,
    Observations,
    Reference,
    SuggestionText,
)
from portorium.outcomes.taxonomy import CorrectablePath, Severity, TypeCode
from portorium.plugins.client import CallStatus
from portorium.plugins.suggest import FallbackReason, Source
from portorium.rules.models import Code as ControlCode

Status = Literal["open", "paused", "pending_external", "signed"]
Answer = Literal["confirmed", "not_confirmed", "not_checked"]
PendingReason = Literal["laboratory_analysis", "origin_verification", "valuation_query", "other"]
ScanOutcome = Literal["clear", "anomaly", "not_conclusive"]
ResolutionKind = Literal["confirmed", "other_type", "administrative"]
"""A candidate confirmed, another type picked, or an administrative correction."""
ProposalStatus = Literal["proposed", "confirmed", "rejected"]
FindingDecision = Literal["confirmed", "other_type", "added"]
"""What the officer did: confirmed what was proposed, chose another type, or added it."""
DropReason = Literal[
    "unknown_type", "undeclared_field", "invalid_value", "no_such_line", "not_line_level"
]
Via = Literal["next", "direct", "newer_controlled_version"]
"""Opened with "start next", directly on a declaration chosen by the officer, or directly on a
version with a control outcome decided after the version a signed report inspected."""
OpeningReason = Literal["declarant_present", "urgent_cargo", "supervisor_instruction", "other"]
"""Why an officer opened a declaration directly rather than with "start next"."""
ClockKind = Literal["opened", "paused", "resumed", "pending_entered", "pending_left", "signed"]
DeclaredResult = Literal["inconclusive", "not_performed"]
"""A result the officer chooses; otherwise the result follows from the findings."""
OutcomeReason = Literal[
    "insufficient_evidence",
    "analysis_inconclusive",
    "goods_unavailable",
    "declaration_cancelled",
    "unsafe_conditions",
    "other",
]
OUTCOME_REASONS: dict[str, frozenset[str]] = {
    "inconclusive": frozenset({"insufficient_evidence", "analysis_inconclusive", "other"}),
    "not_performed": frozenset(
        {"goods_unavailable", "declaration_cancelled", "unsafe_conditions", "other"}
    ),
}
"""The reasons each declared result may give."""
ItemId = Annotated[str, Field(max_length=16)]
"""An identifier the server gives within one inspection: ``C1``, ``F3``, ``P2``, ``S1``."""
SuggestionDropReason = Literal[
    "unknown_type",
    "undeclared_field",
    "invalid_value",
    "no_such_line",
    "not_line_level",
    "invalid_candidate",
]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Candidate(_Frozen):
    """A finding type a correction proposes, with what the correction fills in."""

    type: TypeCode
    rank: int
    """1 for the best match."""
    line_no: int | None = None
    prefill: dict[str, str] = Field(default_factory=dict)


class Resolution(_Frozen):
    kind: ResolutionKind
    finding_id: ItemId | None = None
    justification: str | None = None
    """Why an administrative correction proposes no finding."""


class Correction(_Frozen):
    id: ItemId
    path: CorrectablePath
    line_no: int | None = None
    declared: str | None = None
    found: str | None = None
    justification: str | None = None
    """Why a declared line was removed."""
    candidates: list[Candidate] = Field(default_factory=list)
    resolution: Resolution | None = None


class CorrectionSource(_Frozen):
    source: Literal["correction"] = "correction"
    correction_id: ItemId


class AutomaticSource(_Frozen):
    source: Literal["automatic"] = "automatic"
    proposal_id: ItemId
    plugin_id: str
    plugin_version: str
    model_version: str | None = None


class TextToFindingSource(_Frozen):
    """A finding drafted from the officer's own sentence by the text-to-finding plugin (P9):
    candidate ``candidate`` (from 0) of suggestion ``suggestion_id``."""

    source: Literal["text_to_finding"] = "text_to_finding"
    suggestion_id: ItemId
    candidate: int = Field(ge=0)


class OfficerSource(_Frozen):
    source: Literal["officer"] = "officer"


Provenance = Annotated[
    CorrectionSource | AutomaticSource | TextToFindingSource | OfficerSource,
    Field(discriminator="source"),
]


class Finding(_Frozen):
    id: ItemId
    type: TypeCode
    line_no: int | None = None
    fields: dict[str, str] = Field(default_factory=dict)
    """Canonical values by field name; the line is ``line_no``."""
    left_for_risk_office: list[str] = Field(default_factory=list)
    """Fields the officer leaves for the risk office to complete."""
    severity: Severity
    locked: list[str] = Field(default_factory=list)
    """Fields filled from the source, which the officer cannot change."""
    provenance: Provenance
    decision: FindingDecision


class Proposal(_Frozen):
    """A finding a signal provider proposed, as copied into the inspection when it opened."""

    id: ItemId
    plugin_id: str
    plugin_version: str
    model_version: str | None = None
    type: TypeCode
    line_no: int | None = None
    prefill: dict[str, str] = Field(default_factory=dict)
    confidence: float | None = None
    rationale: str = ""
    status: ProposalStatus = "proposed"
    finding_id: ItemId | None = None
    rejection: str | None = None


class Dropped(_Frozen):
    """Something a plugin proposed that the taxonomy in force did not accept."""

    plugin_id: str
    index: int
    """Position of the proposal in the plugin's answer."""
    type: str
    field: str | None = None
    """``None`` when the whole proposal was dropped."""
    reason: DropReason


class SuggestedCandidate(_Frozen):
    """A finding type the text-to-finding plugin proposed, as the findings list accepted it."""

    type: TypeCode
    confidence: float = Field(ge=0.0, le=1.0)
    matched_terms: list[str] = Field(default_factory=list)
    prefill: dict[str, str] = Field(default_factory=dict)
    """Canonical values by field name, as finding fields hold them."""
    line_no: int | None = None


class SuggestionDrop(_Frozen):
    """Something a suggestion's answer held that the findings list did not accept."""

    index: int
    """Position of the candidate in the plugin's answer."""
    type: str | None = None
    """``None`` when the candidate did not even say which type it was."""
    field: str | None = None
    """``None`` when the whole candidate was dropped."""
    reason: SuggestionDropReason


class Suggestion(_Frozen):
    """One exchange with the text-to-finding plugin: what the officer wrote, who answered, how,
    and what the findings list kept of the answer. A failed call is recorded too."""

    id: ItemId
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
    candidates: list[SuggestedCandidate] = Field(default_factory=list)
    dropped: list[SuggestionDrop] = Field(default_factory=list)


class ReasonCheck(_Frozen):
    reason: str
    """``rule:<rule id>@<version>`` or ``signal:<plugin id>.<signal>``."""
    answer: Answer | None = None
    """Never pre-answered."""


class ChecklistTick(_Frozen):
    item: Code
    ticked: bool = False


class Scan(_Frozen):
    result: ScanOutcome
    note: Note | None = None


class Sample(_Frozen):
    reference: Reference
    description: Note | None = None


class Intelligence(_Frozen):
    category: Code
    note: Note


class Details(_Frozen):
    """What the officer reports about how the inspection went. Unset until written."""

    control_performed: ControlCode | None = None
    scope: Code | None = None
    scan: Scan | None = None
    declarant_present: bool | None = None
    declarant_acknowledged: bool | None = None
    seals_broken: list[Reference] = Field(default_factory=list, max_length=100)
    seals_applied: list[Reference] = Field(default_factory=list, max_length=100)
    samples: list[Sample] = Field(default_factory=list, max_length=50)
    documents_checked: list[Annotated[int, Field(ge=0)]] = Field(
        default_factory=list, max_length=200
    )
    """Positions in the declaration's ``documents``."""
    observations: Observations | None = None
    intelligence: Intelligence | None = None


class Pending(_Frozen):
    reason: PendingReason
    note: Note | None = None
    expected_on: date
    since: datetime


class TimeNote(_Frozen):
    note: Note
    at: datetime


class ClockEntry(_Frozen):
    kind: ClockKind
    at: datetime


class DeclaredOutcome(_Frozen):
    """The result the officer records instead of the one the findings give, with why."""

    result: DeclaredResult
    reason: OutcomeReason
    note: Note

    @model_validator(mode="after")
    def _reason_fits_the_result(self) -> Self:
        if self.reason not in OUTCOME_REASONS[self.result]:
            raise ValueError(f"'{self.reason}' is not a reason for {self.result}")
        return self


class Revises(_Frozen):
    """The signed report a revision supersedes, and the officer's reason for correcting it;
    ``None`` when the revision inspects a newer controlled version instead (see ``Opening``)."""

    report_id: str
    report_sha256: str
    reason: Note | None = None


class Opening(_Frozen):
    """How the inspection was opened. A direct opening has a reason, and ``other`` a note."""

    via: Via
    reason: OpeningReason | None = None
    note: Note | None = None
    officer_initiated: bool = False
    """No version of the declaration had a control outcome: the officer chose to inspect it."""


class InspectionState(_Frozen):
    inspection_id: str
    decision_id: str
    """The latest version of the declaration decided when the inspection opened."""
    controlling_decision_id: str
    """The strictest control outcome among the declaration's versions then: the instruction."""
    declaration_id: str
    declaration_version: int
    office: str
    control_type: str
    """The controlling decision's control type, whose checklist the inspection follows."""
    opening: Opening
    taxonomy_version: int
    settings_version: int
    policy_version: int
    status: Status
    owner: str
    sequence: int
    hash: str
    opened_at: datetime
    updated_at: datetime
    clock: list[ClockEntry]
    pending: Pending | None = None
    time_notes: list[TimeNote] = Field(default_factory=list)
    corrections: list[Correction] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)
    proposals: list[Proposal] = Field(default_factory=list)
    dropped: list[Dropped] = Field(default_factory=list)
    suggestions: list[Suggestion] = Field(default_factory=list)
    """Every exchange with the text-to-finding plugin, ``S1`` first; never removed."""
    reason_checks: list[ReasonCheck] = Field(default_factory=list)
    checklist: list[ChecklistTick] = Field(default_factory=list)
    details: Details = Field(default_factory=Details)
    outcome: DeclaredOutcome | None = None
    """A result the officer chose; ``None`` lets the findings give it."""
    revision: int = 1
    """1 for the first draft of a declaration's inspection; a revision corrects a signed one."""
    revises: Revises | None = None
    report_id: str | None = None
    """The report the inspection was signed into."""
    corrections_made: int = 0
    """How many corrections were ever recorded, so an identifier is never reused."""
    findings_made: int = 0

    def correction(self, correction_id: str) -> Correction | None:
        return next((item for item in self.corrections if item.id == correction_id), None)

    def finding(self, finding_id: str) -> Finding | None:
        return next((item for item in self.findings if item.id == finding_id), None)

    def proposal(self, proposal_id: str) -> Proposal | None:
        return next((item for item in self.proposals if item.id == proposal_id), None)

    def suggestion(self, suggestion_id: str) -> Suggestion | None:
        return next((item for item in self.suggestions if item.id == suggestion_id), None)

    def added_lines(self) -> set[int]:
        return {
            item.line_no
            for item in self.corrections
            if item.path == "line.added" and item.line_no is not None
        }
