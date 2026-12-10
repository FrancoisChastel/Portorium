"""Build a report from its frozen inputs.

``build_report(frozen_inputs, taxonomy, settings)`` is pure: the same frozen inputs, with the
taxonomy and settings versions they name, always give the same report, and so the same hash. The
builder is versioned like the decision index: the frozen inputs name the builder version they
were signed with (``versions.report_builder``), and verification builds them again with that
version, so a later change to what a report shows adds a version (``BUILDERS``) instead of
turning every signed report into a mismatch.

Pure: no database, no clock, no state.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from portorium.canonical import digest
from portorium.configuration.document import SettingsDocument
from portorium.outcomes.taxonomy import FindingType, TaxonomyDocument
from portorium.reports import reading
from portorium.reports.model import (
    AiConfirmed,
    AiContribution,
    AiDropped,
    AiProposal,
    AiRejected,
    ChainHead,
    ChecklistLine,
    DocumentChecked,
    Header,
    IntelligenceSignal,
    Report,
    ReportCorrection,
    ReportDetails,
    ReportFinding,
    ReportResolution,
    Supersedes,
    TextToFindingContribution,
    TimeNoteLine,
    Versions,
)
from portorium.reports.results import Choice, Counted, ResultOut, derive_result, is_material

REPORT_BUILDER_VERSION = 2
"""The builder new reports are signed with. Version 2 adds the text-to-finding plugins to the AI
contributions; version 1 still builds every report signed with it, unchanged."""
AnyFrozen = reading.FrozenInputs | reading.FrozenInputsV2
AnyDraft = reading.Draft | reading.DraftV2
Contribution = AiContribution | TextToFindingContribution


def _finding(
    item: reading.Finding | reading.FindingV2, kinds: Mapping[str, FindingType]
) -> ReportFinding:
    kind = kinds.get(item.type)
    if kind is None:
        raise ValueError(f"The taxonomy has no type {item.type}.")
    return ReportFinding(
        **item.model_dump(),
        category=kind.category,
        infraction=kind.infraction,
        material=is_material(item.severity),
    )


def _correction(item: reading.Correction) -> ReportCorrection:
    resolution = item.resolution
    return ReportCorrection(
        **item.model_dump(exclude={"candidates", "resolution"}),
        proposed_types=[candidate.type for candidate in item.candidates],
        resolution=None if resolution is None else ReportResolution(**resolution.model_dump()),
        administrative=resolution is not None and resolution.kind == "administrative",
    )


def _contribution(plugin_id: str, draft: AnyDraft) -> AiContribution:
    proposals = [item for item in draft.proposals if item.plugin_id == plugin_id]
    first = proposals[0] if proposals else None
    return AiContribution(
        plugin_id=plugin_id,
        plugin_version=None if first is None else first.plugin_version,
        model_version=None if first is None else first.model_version,
        proposed=[AiProposal(proposal=p.id, type=p.type, line_no=p.line_no) for p in proposals],
        confirmed=[
            AiConfirmed(proposal=p.id, type=p.type, finding_id=p.finding_id)
            for p in proposals
            if p.status == "confirmed"
        ],
        rejected=[
            AiRejected(proposal=p.id, type=p.type, reason=p.rejection)
            for p in proposals
            if p.status == "rejected"
        ],
        dropped=[
            AiDropped(index=d.index, type=d.type, field=d.field, reason=d.reason)
            for d in draft.dropped
            if d.plugin_id == plugin_id
        ],
    )


def _contributions(draft: AnyDraft) -> list[AiContribution]:
    """Per signal provider, in the order of the proposals, then of what was dropped."""
    named = [p.plugin_id for p in draft.proposals] + [d.plugin_id for d in draft.dropped]
    return [_contribution(plugin_id, draft) for plugin_id in dict.fromkeys(named)]


def _text_to_finding(plugin_id: str, draft: reading.DraftV2) -> TextToFindingContribution:
    asked = [item for item in draft.suggestions if item.plugin_id == plugin_id]
    ids = {item.id for item in asked}
    used = {
        (source.get("suggestion_id"), source.get("candidate"))
        for source in (finding.provenance for finding in draft.findings)
        if source.get("source") == "text_to_finding" and source.get("suggestion_id") in ids
    }
    reasons = Counter(item.fallback_reason for item in asked if item.fallback_reason is not None)
    return TextToFindingContribution(
        plugin_id=plugin_id,
        capability="text_to_findings",
        plugin_versions=list(dict.fromkeys(item.plugin_version for item in asked)),
        model_versions=list(dict.fromkeys(i.model_version for i in asked if i.model_version)),
        suggestions=len(asked),
        failed=sum(item.status != "ok" for item in asked),
        candidates_offered=sum(len(item.candidates) for item in asked),
        candidates_used=len(used),
        fallback_reasons=dict(sorted(reasons.items())),
    )


def _text_to_finding_contributions(draft: reading.DraftV2) -> list[TextToFindingContribution]:
    """Per text-to-finding plugin, in the order it was first asked."""
    named = dict.fromkeys(item.plugin_id for item in draft.suggestions)
    return [_text_to_finding(plugin_id, draft) for plugin_id in named]


def _details(details: reading.Details) -> ReportDetails:
    return ReportDetails(
        scope=details.scope,
        scan=None if details.scan is None else details.scan.model_dump(),
        declarant_present=details.declarant_present,
        declarant_acknowledged=details.declarant_acknowledged,
        seals_broken=details.seals_broken,
        seals_applied=details.seals_applied,
        samples=[sample.model_dump() for sample in details.samples],
    )


def _header(frozen: AnyFrozen, settings: SettingsDocument) -> Header:
    times, versions = frozen.times, frozen.versions
    return Header(
        **frozen.model_dump(
            include={
                "declaration_id",
                "declaration_version",
                "decision_id",
                "controlling_decision_id",
                "office",
            }
        ),
        control_instructed=frozen.control_type,
        control_performed=frozen.draft.details.control_performed,
        officer=frozen.signer,
        opened_at=times.opened_at,
        signed_at=times.signed_at,
        active_seconds=times.active_seconds,
        versions=Versions(**versions.model_dump(exclude={"report_builder"})),
        official_language=settings.report_language,
    )


def _result(draft: AnyDraft, taxonomy: TaxonomyDocument) -> ResultOut:
    outcome = draft.outcome
    declared = None if outcome is None else Choice(outcome.result, outcome.reason, outcome.note)
    counted = [Counted(item.id, item.type, item.severity) for item in draft.findings]
    infractions = {kind.code for kind in taxonomy.types if kind.infraction}
    return derive_result(counted, infractions, declared)


def _assemble(
    stored: Mapping[str, Any],
    frozen: AnyFrozen,
    documents: tuple[TaxonomyDocument, SettingsDocument],
    version: int,
    contributions: Sequence[Contribution],
) -> Report:
    taxonomy, settings = documents
    draft, signal = frozen.draft, frozen.draft.details.intelligence
    kinds = {kind.code: kind for kind in taxonomy.types}
    supersedes = frozen.supersedes
    return Report(
        report_builder_version=version,
        inspection_id=frozen.inspection_id,
        revision=frozen.revision,
        supersedes=None if supersedes is None else Supersedes(**supersedes.model_dump()),
        header=_header(frozen, settings),
        result=_result(draft, taxonomy),
        findings=[_finding(item, kinds) for item in draft.findings],
        corrections=[_correction(item) for item in draft.corrections],
        reason_checks={check.reason: check.answer for check in draft.reason_checks},
        checklist=[ChecklistLine(item=tick.item, ticked=tick.ticked) for tick in draft.checklist],
        details=_details(draft.details),
        documents_checked=[
            DocumentChecked(**document.model_dump()) for document in frozen.documents_checked
        ],
        observations=draft.details.observations,
        intelligence=None if signal is None else IntelligenceSignal(**signal.model_dump()),
        ai_contributions=list(contributions),
        time_notes=[TimeNoteLine(**note.model_dump()) for note in frozen.times.notes],
        chain=ChainHead(**frozen.head.model_dump()),
        frozen_inputs_sha256=digest(stored),
    )


def _build_v1(
    stored: Mapping[str, Any], taxonomy: TaxonomyDocument, settings: SettingsDocument
) -> Report:
    frozen = reading.FrozenInputs.model_validate(stored)
    return _assemble(stored, frozen, (taxonomy, settings), 1, _contributions(frozen.draft))


def _build_v2(
    stored: Mapping[str, Any], taxonomy: TaxonomyDocument, settings: SettingsDocument
) -> Report:
    """Version 1, and each text-to-finding plugin's contribution after the signal providers'."""
    frozen = reading.FrozenInputsV2.model_validate(stored)
    draft = frozen.draft
    contributions: list[Contribution] = [
        *_contributions(draft),
        *_text_to_finding_contributions(draft),
    ]
    return _assemble(stored, frozen, (taxonomy, settings), 2, contributions)


Builder = Callable[[Mapping[str, Any], TaxonomyDocument, SettingsDocument], Report]
BUILDERS: dict[int, Builder] = {1: _build_v1, 2: _build_v2}


class UnknownBuilder(ValueError):
    """The frozen inputs name a builder version this release does not have."""


def builder_version(stored: Mapping[str, Any]) -> int:
    """The builder version the frozen inputs were signed with."""
    versions = stored.get("versions")
    version = versions.get("report_builder") if isinstance(versions, Mapping) else None
    if not isinstance(version, int) or isinstance(version, bool):
        raise ValueError("The frozen inputs name no report builder version.")
    return version


READERS: dict[int, type[reading.FrozenInputs] | type[reading.FrozenInputsV2]] = {
    1: reading.FrozenInputs,
    2: reading.FrozenInputsV2,
}
"""What each builder version reads of the frozen inputs."""


def read_frozen(stored: Mapping[str, Any]) -> AnyFrozen:
    """The frozen inputs as the builder version they name reads them. Raises ``ValueError``
    (``UnknownBuilder``, or ``pydantic.ValidationError``) when they cannot be read."""
    version = builder_version(stored)
    reader = READERS.get(version)
    if reader is None:
        raise UnknownBuilder(f"Report builder version {version} is unknown.")
    return reader.model_validate(stored)


def build_report(
    stored: Mapping[str, Any], taxonomy: TaxonomyDocument, settings: SettingsDocument
) -> Report:
    """The report the frozen inputs ``stored`` give, by the builder version they name, with the
    taxonomy and settings versions they name. Raises ``ValueError`` (``UnknownBuilder``, or
    ``pydantic.ValidationError``) when they cannot be read."""
    version = builder_version(stored)
    build = BUILDERS.get(version)
    if build is None:
        raise UnknownBuilder(f"Report builder version {version} is unknown.")
    return build(stored, taxonomy, settings)


def report_digest(report: Report) -> str:
    """``report_sha256``: the SHA-256 of the report's canonical JSON."""
    return digest(report.stored())
