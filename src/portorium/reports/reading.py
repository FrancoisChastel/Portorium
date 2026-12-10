"""What the report builders read of the frozen inputs: version 1, and what version 2 adds.

Only the keys they use: other keys are ignored and types are not coerced, as the decision index
reads a stored decision. So the inspection's own models can grow without changing a report that
was signed; a change to what a report shows is a new builder version (``builder.BUILDERS``).
Version 2 also reads the exchanges with the text-to-finding plugin, and a finding's provenance
may hold a number (the position of the candidate it used).

Pure: it validates values and holds no state.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict


class _Read(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore", strict=True)


class Candidate(_Read):
    type: str


class Resolution(_Read):
    kind: str
    finding_id: str | None
    justification: str | None


class Correction(_Read):
    id: str
    path: str
    line_no: int | None
    declared: str | None
    found: str | None
    justification: str | None
    candidates: list[Candidate]
    resolution: Resolution | None


class _FindingBase(_Read):
    id: str
    type: str
    line_no: int | None
    fields: dict[str, str]
    left_for_risk_office: list[str]
    severity: str
    decision: str


class Finding(_FindingBase):
    provenance: dict[str, str | None]


class Proposal(_Read):
    id: str
    plugin_id: str
    plugin_version: str
    model_version: str | None
    type: str
    line_no: int | None
    status: str
    finding_id: str | None
    rejection: str | None


class Dropped(_Read):
    plugin_id: str
    index: int
    type: str
    field: str | None
    reason: str


class ReasonCheck(_Read):
    reason: str
    answer: str | None


class Tick(_Read):
    item: str
    ticked: bool


class Scan(_Read):
    result: str
    note: str | None


class Sample(_Read):
    reference: str
    description: str | None


class Intelligence(_Read):
    category: str
    note: str


class Details(_Read):
    control_performed: str | None
    scope: str | None
    scan: Scan | None
    declarant_present: bool | None
    declarant_acknowledged: bool | None
    seals_broken: list[str]
    seals_applied: list[str]
    samples: list[Sample]
    observations: str | None
    intelligence: Intelligence | None


class Outcome(_Read):
    result: Literal["inconclusive", "not_performed"]
    reason: str
    note: str


class _DraftBase(_Read):
    corrections: list[Correction]
    proposals: list[Proposal]
    dropped: list[Dropped]
    reason_checks: list[ReasonCheck]
    checklist: list[Tick]
    details: Details
    outcome: Outcome | None


class Draft(_DraftBase):
    findings: list[Finding]


class Document(_Read):
    position: int
    kind: str
    number: str
    date: str | None
    issuer: str | None
    reference: str | None
    sha256: str | None


class TimeNote(_Read):
    note: str
    at: str


class Times(_Read):
    opened_at: str
    signed_at: str
    active_seconds: int
    notes: list[TimeNote]


class Versions(_Read):
    taxonomy: int
    taxonomy_sha256: str
    settings: int
    settings_sha256: str
    policy: int
    report_builder: int
    renderer: int


class Head(_Read):
    last_sequence: int
    last_hash: str


class Supersedes(_Read):
    report_id: str
    report_sha256: str
    reason: str | None


class _FrozenBase(_Read):
    inspection_id: str
    revision: int
    supersedes: Supersedes | None
    decision_id: str
    controlling_decision_id: str
    declaration_id: str
    declaration_version: int
    office: str
    control_type: str
    documents_checked: list[Document]
    times: Times
    versions: Versions
    head: Head
    signer: str


class FrozenInputs(_FrozenBase):
    draft: Draft


class FindingV2(_FindingBase):
    provenance: dict[str, str | int | None]


class Suggestion(_Read):
    id: str
    plugin_id: str
    plugin_version: str
    model_version: str | None
    status: str
    fallback_reason: str | None
    candidates: list[Candidate]


class DraftV2(_DraftBase):
    findings: list[FindingV2]
    suggestions: list[Suggestion]


class FrozenInputsV2(_FrozenBase):
    draft: DraftV2
