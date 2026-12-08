"""What is still wrong with a draft, and what of it stands in the way of signing.

A draft may be incomplete while the officer works, so these are reported, not refused:

- two findings whose types conflict: per line between line-level types when both have a line,
  per inspection otherwise (``docs/outcomes.md``);
- a required field neither filled in nor left for the risk office;
- a finding on a line that is neither declared nor added by a correction;
- an automatic finding neither confirmed nor rejected;
- a reason not answered;
- no control performed, or a scope that is not one of the control performed;
- a correction not resolved: it must propose a finding or be an administrative correction;
- evidence on an inspection the officer says was not performed: a finding, a correction, a
  reason answered ``confirmed`` or ``not_confirmed``, or a ticked checklist item;
- an infraction among the findings of an inspection the officer calls inconclusive: the result
  would hide it.

Each of these blocks signing. Two problems do not: an unticked checklist item, reported so that
it stays visible (the report lists it), and a version of the declaration decided after the
inspection opened, which the report will name.

Pure: values in, values out.
"""

from __future__ import annotations

from collections.abc import Iterator
from itertools import combinations

from pydantic import BaseModel, ConfigDict, Field

from portorium.configuration.document import SettingsDocument
from portorium.declarations.models import Declaration
from portorium.inspections.state import Finding, InspectionState
from portorium.outcomes.taxonomy import LINE_NO, FindingType, TaxonomyDocument


class Problem(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    code: str
    blocking: bool
    """Whether it stands in the way of signing."""
    message: str
    about: list[str] = Field(default_factory=list)
    """What it is about: findings, corrections, proposals, reasons or checklist items."""
    field: str | None = None


def _conflicts(state: InspectionState, kinds: dict[str, FindingType]) -> Iterator[Problem]:
    for first, second in combinations(state.findings, 2):
        if second.type not in kinds[first.type].conflicts:
            continue
        both_on_lines = kinds[first.type].is_line_level and kinds[second.type].is_line_level
        lines_known = first.line_no is not None and second.line_no is not None
        if both_on_lines and lines_known and first.line_no != second.line_no:
            continue
        yield Problem(
            code="finding_conflict",
            blocking=True,
            message=f"Findings of types {first.type} and {second.type} cannot both be recorded.",
            about=[first.id, second.id],
        )


def _missing(finding: Finding, kind: FindingType) -> Iterator[Problem]:
    for field in kind.fields:
        filled = (
            finding.line_no is not None if field.name == LINE_NO else field.name in finding.fields
        )
        if field.required and not filled and field.name not in finding.left_for_risk_office:
            yield Problem(
                code="field_missing",
                blocking=True,
                message=f"Fill in '{field.name}' or leave it for the risk office.",
                about=[finding.id],
                field=field.name,
            )


def _findings(
    state: InspectionState, snapshot: Declaration, kinds: dict[str, FindingType]
) -> Iterator[Problem]:
    lines = {line.line_no for line in snapshot.line_items} | state.added_lines()
    for finding in state.findings:
        yield from _missing(finding, kinds[finding.type])
        if finding.line_no is not None and finding.line_no not in lines:
            yield Problem(
                code="line_unknown",
                blocking=True,
                message=f"The declaration has no line {finding.line_no}.",
                about=[finding.id],
            )
    yield from _conflicts(state, kinds)


def _undecided(state: InspectionState) -> Iterator[Problem]:
    for correction in state.corrections:
        if correction.resolution is None:
            yield Problem(
                code="correction_unresolved",
                blocking=True,
                message=f"Correction {correction.id} needs a finding or a justification.",
                about=[correction.id],
            )
    for proposal in state.proposals:
        if proposal.status == "proposed":
            yield Problem(
                code="proposal_undecided",
                blocking=True,
                message=f"Automatic finding {proposal.id} must be confirmed or rejected.",
                about=[proposal.id],
            )
    for check in state.reason_checks:
        if check.answer is None:
            yield Problem(
                code="reason_unanswered",
                blocking=True,
                message="Say whether this reason was confirmed, not confirmed or not checked.",
                about=[check.reason],
            )


def scopes_of(settings: SettingsDocument, control_type: str | None) -> set[str]:
    """The physical scopes the settings give a control type; none for one they do not configure."""
    configured = None if control_type is None else settings.control_types.get(control_type)
    return set() if configured is None else {scope.id for scope in configured.physical_scopes}


def _details(state: InspectionState, settings: SettingsDocument) -> Iterator[Problem]:
    details = state.details
    if details.control_performed is None:
        yield Problem(
            code="control_performed_missing",
            blocking=True,
            message="Say which control was performed.",
            field="control_performed",
        )
    elif details.scope is not None and details.scope not in scopes_of(
        settings, details.control_performed
    ):
        yield Problem(
            code="scope_invalid",
            blocking=True,
            message=f"'{details.scope}' is not a scope of {details.control_performed}.",
            field="scope",
        )
    for tick in state.checklist:
        if not tick.ticked:
            yield Problem(
                code="checklist_unticked",
                blocking=False,
                message=f"Checklist item '{tick.item}' is not ticked.",
                about=[tick.item],
            )


def _evidence(state: InspectionState) -> list[str]:
    """What shows that an inspection was performed: its findings, corrections, reasons it
    confirmed or not, and ticked checklist items."""
    answered = [c.reason for c in state.reason_checks if c.answer in ("confirmed", "not_confirmed")]
    return [
        *(finding.id for finding in state.findings),
        *(correction.id for correction in state.corrections),
        *answered,
        *(tick.item for tick in state.checklist if tick.ticked),
    ]


def _outcome(state: InspectionState, kinds: dict[str, FindingType]) -> Iterator[Problem]:
    outcome = state.outcome
    if outcome is None:
        return
    if outcome.result == "not_performed" and (evidence := _evidence(state)):
        yield Problem(
            code="not_performed_with_evidence",
            blocking=True,
            message="An inspection that was not performed records no finding, correction, "
            "answered reason or ticked item.",
            about=evidence,
        )
    infractions = [f.id for f in state.findings if kinds[f.type].infraction]
    if outcome.result == "inconclusive" and infractions:
        yield Problem(
            code="inconclusive_with_infraction",
            blocking=True,
            message="An infraction was found, so the result is an irregularity, not inconclusive.",
            about=infractions,
        )


def _newer(state: InspectionState, newest_version: int | None) -> Iterator[Problem]:
    if newest_version is not None and newest_version > state.declaration_version:
        yield Problem(
            code="newer_version_decided",
            blocking=False,
            message=(
                f"Version {newest_version} of the declaration was decided after this inspection "
                f"opened on version {state.declaration_version}."
            ),
        )


def problems(
    state: InspectionState,
    snapshot: Declaration,
    taxonomy: TaxonomyDocument,
    settings: SettingsDocument,
    newest_version: int | None = None,
) -> list[Problem]:
    """Everything still wrong with the draft, findings first. ``taxonomy`` and ``settings`` are
    the versions in force when the inspection opened; ``newest_version`` is the latest version
    of the declaration decided by now."""
    kinds = {kind.code: kind for kind in taxonomy.types}
    return [
        *_findings(state, snapshot, kinds),
        *_undecided(state),
        *_outcome(state, kinds),
        *_details(state, settings),
        *_newer(state, newest_version),
    ]


def blockers(
    state: InspectionState,
    snapshot: Declaration,
    taxonomy: TaxonomyDocument,
    settings: SettingsDocument,
    newest_version: int | None = None,
) -> list[Problem]:
    """The problems that stand in the way of signing."""
    found = problems(state, snapshot, taxonomy, settings, newest_version)
    return [problem for problem in found if problem.blocking]
