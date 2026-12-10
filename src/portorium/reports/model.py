"""The signed report: code-based JSON, codes and values, never words.

A report names finding types, fields, checklist items, scopes, control types and categories by
their codes, and holds values in the canonical form the inspection stored them in, so the same
report can be shown in any language (``render``). Times are the ISO 8601 strings the frozen inputs
hold, copied as they are. ``report_sha256`` is the SHA-256 of ``report.model_dump(mode="json")``
in canonical JSON (``portorium.canonical``). See ``docs/reports.md``.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from portorium.reports.results import ResultOut


class _Out(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Versions(_Out):
    """The documents and the renderer the report is worded with, under its signature."""

    taxonomy: int
    taxonomy_sha256: str
    settings: int
    settings_sha256: str
    policy: int
    renderer: int


class Header(_Out):
    declaration_id: str
    declaration_version: int
    """The version inspected."""
    decision_id: str
    controlling_decision_id: str
    office: str
    control_instructed: str
    """The controlling decision's control type."""
    control_performed: str | None
    officer: str | None
    """The subject who signed; withheld (``null``) from a delegated token's reads."""
    opened_at: str
    signed_at: str
    active_seconds: int
    versions: Versions
    official_language: str
    """The settings' ``report_language``: the language the report is signed and printed in."""


class Supersedes(_Out):
    report_id: str
    report_sha256: str
    reason: str | None


class ReportFinding(_Out):
    id: str
    type: str
    category: str
    line_no: int | None
    fields: dict[str, str]
    left_for_risk_office: list[str]
    severity: str
    infraction: bool
    material: bool
    provenance: dict[str, str | int | None]
    """Where the finding came from; a text-to-finding candidate's position is a number."""
    decision: str


class ReportResolution(_Out):
    kind: str
    finding_id: str | None
    justification: str | None


class ReportCorrection(_Out):
    id: str
    path: str
    line_no: int | None
    declared: str | None
    found: str | None
    justification: str | None
    """Why a declared line was removed."""
    proposed_types: list[str]
    resolution: ReportResolution | None
    administrative: bool
    """An administrative correction records no finding; its resolution says why."""


class ChecklistLine(_Out):
    item: str
    ticked: bool


class ReportDetails(_Out):
    scope: str | None
    scan: dict[str, str | None] | None
    declarant_present: bool | None
    declarant_acknowledged: bool | None
    seals_broken: list[str]
    seals_applied: list[str]
    samples: list[dict[str, str | None]]


class DocumentChecked(_Out):
    position: int
    """Its place in the declaration's ``documents``, from 0."""
    kind: str
    number: str
    date: str | None
    issuer: str | None
    reference: str | None
    sha256: str | None


class IntelligenceSignal(_Out):
    category: str
    note: str


class AiProposal(_Out):
    proposal: str
    type: str
    line_no: int | None


class AiConfirmed(_Out):
    proposal: str
    type: str
    finding_id: str | None


class AiRejected(_Out):
    proposal: str
    type: str
    reason: str | None


class AiDropped(_Out):
    index: int
    type: str
    field: str | None
    reason: str


class AiContribution(_Out):
    """What one signal provider proposed, and what the officer made of it."""

    plugin_id: str
    plugin_version: str | None
    model_version: str | None
    proposed: list[AiProposal]
    confirmed: list[AiConfirmed]
    rejected: list[AiRejected]
    dropped: list[AiDropped]
    """What the taxonomy in force did not accept."""


class TextToFindingContribution(_Out):
    """What one text-to-finding plugin proposed during the inspection, and what was used
    (report builder 2). Counts only: the officer's sentences stay in the frozen inputs."""

    plugin_id: str
    capability: Literal["text_to_findings"]
    plugin_versions: list[str]
    """Each manifest version that was asked, in the order first asked."""
    model_versions: list[str]
    """Each model or heuristic version that answered, in the order first seen."""
    suggestions: int
    """Exchanges recorded, failed calls included."""
    failed: int
    """Exchanges whose call did not succeed: timeout, error or invalid response."""
    candidates_offered: int
    """Candidates the findings list accepted, over every suggestion."""
    candidates_used: int
    """Candidates that are findings of the report."""
    fallback_reasons: dict[str, int]
    """How often the plugin's heuristic answered instead of its model, by reason."""


class TimeNoteLine(_Out):
    note: str
    at: str


class ChainHead(_Out):
    last_sequence: int
    last_hash: str


class Report(_Out):
    report_builder_version: int
    inspection_id: str
    revision: int
    supersedes: Supersedes | None
    header: Header
    result: ResultOut
    findings: list[ReportFinding]
    corrections: list[ReportCorrection]
    reason_checks: dict[str, str | None]
    """Each reason's answer, keyed by reason; never a recommendation."""
    checklist: list[ChecklistLine]
    details: ReportDetails
    documents_checked: list[DocumentChecked]
    observations: str | None
    intelligence: IntelligenceSignal | None
    ai_contributions: list[AiContribution | TextToFindingContribution]
    """Per signal provider, then (from report builder 2) per text-to-finding plugin."""
    time_notes: list[TimeNoteLine]
    chain: ChainHead
    """The head of the inspection's chain, so the signature binds every event."""
    frozen_inputs_sha256: str
    """So the signature binds every frozen input, including those the report does not show."""

    def stored(self) -> dict[str, Any]:
        """The report as JSON, as it is hashed."""
        return self.model_dump(mode="json")
