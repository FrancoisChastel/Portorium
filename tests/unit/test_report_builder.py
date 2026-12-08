"""``build_report`` turns frozen inputs into code-based JSON, the same every time."""

from __future__ import annotations

from typing import Any

import pytest

from portorium.canonical import digest
from portorium.reports.builder import (
    BUILDERS,
    REPORT_BUILDER_VERSION,
    UnknownBuilder,
    build_report,
    report_digest,
)
from portorium.reports.model import AiContribution, Report
from portorium.reports.render import RENDERER_VERSION
from tests.factories import settings, settings_payload, taxonomy, taxonomy_payload, undeclared_goods
from tests.report_inputs import everything


@pytest.fixture(scope="module")
def stored() -> dict[str, Any]:
    return everything()


@pytest.fixture(scope="module")
def report(stored: dict[str, Any]) -> Report:
    return build_report(stored, taxonomy(), settings())


def test_the_header_says_what_was_inspected_by_whom_when_and_under_which_versions(
    report: Report,
) -> None:
    header = report.header

    assert (header.declaration_id, header.declaration_version, header.office) == (
        "D-2026-000001",
        1,
        "NBO",
    )
    assert (header.control_instructed, header.control_performed) == ("physical", "physical")
    assert (header.officer, header.active_seconds, header.official_language) == (
        "officer-flo",
        1800,
        "en",
    )
    assert (header.opened_at, header.signed_at) == (
        "2026-06-15T10:00:00+00:00",
        "2026-06-15T10:30:00+00:00",
    )
    assert header.versions.model_dump() == {
        "taxonomy": 1,
        "taxonomy_sha256": digest(taxonomy_payload()),
        "settings": 1,
        "settings_sha256": digest(settings_payload()),
        "policy": 1,
        "renderer": RENDERER_VERSION,
    }
    assert (report.revision, report.supersedes, report.report_builder_version) == (
        1,
        None,
        REPORT_BUILDER_VERSION,
    )


def test_findings_keep_their_type_severity_provenance_and_decision(report: Report) -> None:
    (finding,) = report.findings

    assert (finding.type, finding.category, finding.line_no, finding.severity) == (
        "VAL.001",
        "VAL",
        1,
        "high",
    )
    assert (finding.infraction, finding.material, finding.decision) == (True, True, "confirmed")
    assert finding.provenance == {
        "source": "automatic",
        "proposal_id": "P1",
        "plugin_id": "value-outlier",
        "plugin_version": "0.2.0",
        "model_version": "m-3",
    }
    assert report.result.model_dump() == {
        "code": "irregularity",
        "declared": False,
        "reason": None,
        "note": None,
        "infractions": ["F1"],
        "material": ["F1"],
    }


def test_administrative_corrections_are_flagged_and_justified(report: Report) -> None:
    (correction,) = report.corrections

    assert (correction.path, correction.line_no, correction.declared, correction.found) == (
        "line.customs_value",
        2,
        "2000",
        "2500",
    )
    assert correction.proposed_types == ["VAL.001"]
    assert correction.administrative is True
    assert correction.resolution is not None
    assert correction.resolution.justification == "The broker keyed the freight into the value."


def test_reason_checks_are_keyed_by_reason_and_the_checklist_lists_every_item(
    report: Report,
) -> None:
    assert report.reason_checks == {
        "rule:R-0000000001@1": "confirmed",
        "signal:ml-scorer.p_fraud": "not_checked",
    }
    assert [(line.item, line.ticked) for line in report.checklist] == [
        ("packages", True),
        ("seals", False),
    ]


def test_details_documents_observations_and_the_intelligence_signal(report: Report) -> None:
    assert report.details.model_dump() == {
        "scope": "partial",
        "scan": {"result": "anomaly", "note": "Dense area at the back."},
        "declarant_present": True,
        "declarant_acknowledged": True,
        "seals_broken": ["S-1"],
        "seals_applied": ["S-2"],
        "samples": [{"reference": "LAB-7", "description": "Two pairs."}],
    }
    (document,) = report.documents_checked
    assert (document.position, document.kind, document.number) == (1, "packing_list", "PL-1")
    assert report.observations == "Cartons relabelled."
    assert report.intelligence is not None
    assert report.intelligence.category == "document_fraud"
    assert [note.note for note in report.time_notes] == ["Waited for the forklift."]


def test_ai_contributions_are_listed_per_plugin_with_what_the_officer_decided(
    report: Report,
) -> None:
    value, scorer = report.ai_contributions
    assert isinstance(value, AiContribution)
    assert isinstance(scorer, AiContribution)

    assert (value.plugin_id, value.plugin_version, value.model_version) == (
        "value-outlier",
        "0.2.0",
        "m-3",
    )
    assert [(p.proposal, p.type) for p in value.proposed] == [("P1", "VAL.001"), ("P2", "QTY.003")]
    assert [(c.proposal, c.finding_id) for c in value.confirmed] == [("P1", "F1")]
    assert [(r.proposal, r.reason) for r in value.rejected] == [("P2", "Counted: none.")]
    assert [d.type for d in value.dropped] == ["XYZ.123"]
    assert (scorer.plugin_id, scorer.plugin_version, scorer.proposed) == ("ml-scorer", None, [])
    assert "confidence" not in repr(report.stored())


def test_the_report_binds_the_chain_head_and_every_frozen_input(
    stored: dict[str, Any], report: Report
) -> None:
    assert report.chain.model_dump() == stored["head"]
    assert report.frozen_inputs_sha256 == digest(stored)
    assert report.stored()["header"]["officer"] == "officer-flo"


def test_the_same_frozen_inputs_always_give_the_same_report_and_hash(
    stored: dict[str, Any], report: Report
) -> None:
    again = build_report(everything(), taxonomy(), settings())

    assert again == report
    assert report_digest(again) == report_digest(report) == digest(report.stored())


def test_keys_the_builder_does_not_use_change_only_the_frozen_inputs_hash(
    stored: dict[str, Any], report: Report
) -> None:
    findings = [finding | {"added_later": "x"} for finding in stored["draft"]["findings"]]
    grown = stored | {"draft": stored["draft"] | {"findings": findings}}

    rebuilt = build_report(grown, taxonomy(), settings())

    assert rebuilt.findings == report.findings
    assert rebuilt.frozen_inputs_sha256 != report.frozen_inputs_sha256


def test_builder_versions_are_registered_and_the_current_one_is_used() -> None:
    assert REPORT_BUILDER_VERSION in BUILDERS
    assert everything()["versions"]["report_builder"] == REPORT_BUILDER_VERSION


@pytest.mark.parametrize(
    ("change", "refused"),
    [
        (lambda s: s | {"versions": s["versions"] | {"report_builder": 99}}, UnknownBuilder),
        (lambda s: s | {"versions": s["versions"] | {"report_builder": "1"}}, ValueError),
        (lambda s: {k: v for k, v in s.items() if k != "versions"}, ValueError),
        (lambda s: s | {"revision": "1"}, ValueError),
        (lambda s: {k: v for k, v in s.items() if k != "head"}, ValueError),
    ],
    ids=["unknown-builder", "builder-not-a-number", "no-versions", "not-strict", "no-head"],
)
def test_frozen_inputs_that_cannot_be_read_are_refused(
    stored: dict[str, Any], change: Any, refused: type[Exception]
) -> None:
    with pytest.raises(refused):
        build_report(change(stored), taxonomy(), settings())


def test_a_finding_of_a_type_the_taxonomy_does_not_have_is_refused(stored: dict[str, Any]) -> None:
    other = taxonomy(types=[undeclared_goods()])

    with pytest.raises(ValueError, match=r"VAL\.001"):
        build_report(stored, other, settings())
