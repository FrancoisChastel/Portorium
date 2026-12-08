"""Resolve a correction: confirm a candidate, pick another type, or justify an administrative one.

A correction proposes finding types through the taxonomy's mappings. The officer confirms one of
them, which creates a finding pre-filled from the correction; picks a type the correction did not
propose, which creates a finding with only the corrected line filled in; or records it as an
administrative correction, with a written justification of at least ten characters and no
finding. Administrative corrections are kept and flagged, so analysts can count them: they are
also a way to hide a finding.

Pure: values in, values out.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from portorium.errors import InvalidRequest
from portorium.inspections.events import CorrectionResolved
from portorium.inspections.findings import Source, build_finding
from portorium.inspections.state import Correction, CorrectionSource, InspectionState, Resolution
from portorium.outcomes.taxonomy import TaxonomyDocument

if TYPE_CHECKING:
    from portorium.inspections.commands import ResolveCorrection


def _refused(message: str) -> InvalidRequest:
    return InvalidRequest(message, details=[{"path": "event", "message": message}])


def _administrative(correction: Correction, command: ResolveCorrection) -> CorrectionResolved:
    if command.type is not None or command.fields or command.left_for_risk_office:
        raise _refused("An administrative correction records no finding.")
    if command.justification is None:
        raise _refused("An administrative correction needs a written justification.")
    resolution = Resolution(kind="administrative", justification=command.justification)
    return CorrectionResolved(correction_id=correction.id, resolution=resolution)


def _source(correction: Correction, command: ResolveCorrection, code: str) -> Source:
    provenance = CorrectionSource(correction_id=correction.id)
    candidate = next((item for item in correction.candidates if item.type == code), None)
    if command.resolution == "confirmed":
        if candidate is None:
            raise _refused(f"Correction {correction.id} does not propose type {code}.")
        return Source(provenance, "confirmed", candidate.line_no, candidate.prefill)
    if candidate is not None:
        raise _refused(f"Correction {correction.id} proposes type {code}: confirm it instead.")
    return Source(provenance, "other_type", correction.line_no)


def resolved(
    state: InspectionState,
    command: ResolveCorrection,
    taxonomy: TaxonomyDocument,
    finding_id: str,
) -> CorrectionResolved:
    correction = state.correction(command.correction_id)
    if correction is None:
        raise _refused(f"The inspection has no correction {command.correction_id}.")
    if command.resolution == "administrative":
        return _administrative(correction, command)
    if command.justification is not None:
        raise _refused("Only an administrative correction takes a justification.")
    if command.type is None:
        raise _refused("Say which finding type the correction shows.")
    source = _source(correction, command, command.type)
    finding = build_finding(taxonomy, finding_id, command.type, command.draft(), source)
    resolution = Resolution(kind=command.resolution, finding_id=finding.id)
    return CorrectionResolved(correction_id=correction.id, resolution=resolution, finding=finding)
