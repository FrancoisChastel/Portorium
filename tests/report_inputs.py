"""Frozen inputs built from inspection drafts, without a database.

``complete`` writes everything a draft of ``tests.inspection_drafts`` needs to be signed;
``frozen`` signs the draft as the service does and returns its frozen inputs as stored JSON.
"""

from __future__ import annotations

import json
from typing import Any

from portorium.canonical import canonical_json, digest
from portorium.inspections.commands import Context
from portorium.inspections.events import Signed
from portorium.reports.builder import REPORT_BUILDER_VERSION
from portorium.reports.frozen import Stamps, frozen_inputs
from portorium.reports.render import RENDERER_VERSION
from tests.factories import settings_payload, taxonomy_payload
from tests.inspection_drafts import RULE_REASON, SIGNAL_REASON, Draft, context, write

UNDERVALUED = {
    "type": "VAL.001",
    "line_no": 1,
    "fields": {"declared_value": "10000", "found_value": "15000"},
}
UNDECLARED = {"type": "QTY.003", "fields": {"quantity": "40", "unit": "pcs"}, "severity": "low"}


def complete(draft: Draft, minutes: float = 10) -> Draft:
    """Reasons answered, checklist half ticked, the control performed given."""
    write(draft, {"kind": "reason_checked", "reason": RULE_REASON, "answer": "confirmed"})
    write(draft, {"kind": "reason_checked", "reason": SIGNAL_REASON, "answer": "not_checked"})
    write(draft, {"kind": "checklist_ticked", "item": "packages", "ticked": True})
    details = {"kind": "details_updated", "control_performed": "physical", "scope": "partial"}
    return write(draft, details, minutes=minutes)


def frozen(draft: Draft, on: Context | None = None, minutes: float = 30) -> dict[str, Any]:
    """Sign ``draft`` ``minutes`` after it opened; its frozen inputs, as JSON."""
    draft.add(Signed(report_id="R-1", revision=draft.state.revision), minutes=minutes)
    snapshot = (on or context()).snapshot
    stamps = Stamps(
        report_builder=REPORT_BUILDER_VERSION,
        renderer=RENDERER_VERSION,
        taxonomy_sha256=digest(taxonomy_payload()),
        settings_sha256=digest(settings_payload()),
    )
    inputs = frozen_inputs(draft.state, snapshot.documents, stamps)
    loaded: dict[str, Any] = json.loads(canonical_json(inputs))
    return loaded


PROPOSED = {"plugin_version": "0.2.0", "model_version": "m-3"}
PROPOSALS = [
    {
        "id": "P1",
        "plugin_id": "value-outlier",
        **PROPOSED,
        "type": "VAL.001",
        "line_no": 1,
        "prefill": {"declared_value": "10000", "found_value": "15000"},
        "confidence": 0.7,
    },
    {"id": "P2", "plugin_id": "value-outlier", **PROPOSED, "type": "QTY.003", "line_no": 2},
]
DROPPED = [
    {"plugin_id": "value-outlier", "index": 2, "type": "XYZ.123", "reason": "unknown_type"},
    {"plugin_id": "ml-scorer", "index": 0, "type": "ABC.001", "reason": "unknown_type"},
]
DETAILS = {
    "kind": "details_updated",
    "scan": {"result": "anomaly", "note": "Dense area at the back."},
    "declarant_present": True,
    "declarant_acknowledged": True,
    "seals_broken": ["S-1"],
    "seals_applied": ["S-2"],
    "samples": [{"reference": "LAB-7", "description": "Two pairs."}],
    "documents_checked": [1],
    "observations": "Cartons relabelled.",
    "intelligence": {"category": "document_fraud", "note": "Same printer as last month."},
}


def everything() -> dict[str, Any]:
    """A draft with something in every section of a report."""
    draft = complete(Draft.opened(proposals=PROPOSALS, dropped=DROPPED))
    write(draft, {"kind": "proposal_confirmed", "proposal_id": "P1"})
    write(draft, {"kind": "proposal_rejected", "proposal_id": "P2", "reason": "Counted: none."})
    correction = {"kind": "correction_recorded", "path": "line.customs_value", "line_no": 2}
    write(draft, correction | {"found": "2500"})
    administrative = "The broker keyed the freight into the value."
    resolved = {"kind": "correction_resolved", "correction_id": "C1"}
    write(draft, resolved | {"resolution": "administrative", "justification": administrative})
    write(draft, DETAILS)
    write(draft, {"kind": "time_note_added", "note": "Waited for the forklift."})
    return frozen(draft)
