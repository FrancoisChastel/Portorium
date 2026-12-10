"""The frozen inputs of a report: everything it is built from, fixed when the inspection is signed.

Signing folds the inspection's events, applies its ``signed`` event and freezes the result:

- what the inspection is of: its id and revision, the report it supersedes, the decision it was
  opened on and the controlling decision, the declaration, the version inspected and the office,
  the control type instructed and how it was opened;
- the folded draft: corrections, findings with their provenance and the officer's decision on
  them, automatic proposals and what was dropped from them, the exchanges with the
  text-to-finding plugin, reason checks, checklist ticks,
  details (control performed, scope, scan, declarant, seals, samples, documents checked,
  observations, intelligence signal) and the declared outcome;
- the declaration's documents that were checked, copied from its snapshot;
- the times: opened, signed, active time and the officer's notes about time;
- the versions of the taxonomy, the settings and the policy in force, the hashes of the taxonomy
  and settings documents (so the official wording is under the signature), and the versions of
  the report builder and the renderer;
- the head of the inspection's chain (the ``signed`` event) and the signer.

The report needs nothing else but the taxonomy and settings versions named here, which never
change once approved. Pure: values in, values out.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from portorium.declarations.models import DeclarationDocument
from portorium.inspections.clock import active_time
from portorium.inspections.state import InspectionState

DRAFT_FIELDS = (
    "corrections",
    "findings",
    "proposals",
    "dropped",
    "suggestions",
    "reason_checks",
    "checklist",
    "details",
    "outcome",
    "corrections_made",
    "findings_made",
)
"""The part of an inspection's state a report freezes, and a revision starts from."""
_OPENED_ON = {
    "inspection_id",
    "revision",
    "decision_id",
    "controlling_decision_id",
    "declaration_id",
    "declaration_version",
    "office",
    "control_type",
    "opening",
}


@dataclass(frozen=True, slots=True)
class Stamps:
    """What a report is built and worded with, besides the inspection: the builder and renderer
    versions, and the hashes of the taxonomy and settings documents as stored."""

    report_builder: int
    renderer: int
    taxonomy_sha256: str
    settings_sha256: str


def _documents(state: InspectionState, documents: Sequence[DeclarationDocument]) -> list[Any]:
    return [
        {"position": position, **documents[position].model_dump(mode="json")}
        for position in sorted(state.details.documents_checked)
    ]


def _times(state: InspectionState) -> dict[str, Any]:
    signed_at = state.updated_at
    return {
        "opened_at": state.opened_at.isoformat(),
        "signed_at": signed_at.isoformat(),
        "active_seconds": int(active_time(state.clock, signed_at).total_seconds()),
        "notes": [{"note": note.note, "at": note.at.isoformat()} for note in state.time_notes],
    }


def frozen_inputs(
    state: InspectionState, documents: Sequence[DeclarationDocument], stamps: Stamps
) -> dict[str, Any]:
    """What the report of ``state`` is built from. ``state`` is the inspection just after its
    ``signed`` event; ``documents`` are those of the declaration version it was opened on."""
    if state.status != "signed":
        raise ValueError("Only a signed inspection is frozen.")
    revises = state.revises
    return {
        **state.model_dump(mode="json", include=_OPENED_ON),
        "supersedes": None if revises is None else revises.model_dump(mode="json"),
        "draft": state.model_dump(mode="json", include=set(DRAFT_FIELDS)),
        "documents_checked": _documents(state, documents),
        "times": _times(state),
        "versions": {
            "taxonomy": state.taxonomy_version,
            "taxonomy_sha256": stamps.taxonomy_sha256,
            "settings": state.settings_version,
            "settings_sha256": stamps.settings_sha256,
            "policy": state.policy_version,
            "report_builder": stamps.report_builder,
            "renderer": stamps.renderer,
        },
        "head": {"last_sequence": state.sequence, "last_hash": state.hash},
        "signer": state.owner,
    }
