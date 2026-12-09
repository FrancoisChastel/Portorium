"""Report builder 2 adds each text-to-finding plugin to the AI contributions (P9).

Per plugin: the suggestions made (failed calls included), how many failed, the candidates the
findings list accepted, how many are findings of the report, and why the plugin's heuristic
answered instead of its model. Builder 1 still builds the reports signed with it, unchanged, and
a revision carries the suggestions of the report it corrects.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from portorium.inspections.events import SuggestionRecorded
from portorium.reports.builder import BUILDERS, build_report
from portorium.reports.model import AiContribution, TextToFindingContribution
from portorium.reports.revising import revision_of
from tests.factories import settings, taxonomy
from tests.inspection_drafts import Draft, write
from tests.report_inputs import complete, everything, frozen

CANDIDATES: list[dict[str, Any]] = [
    {"type": "VAL.001", "confidence": 0.8, "prefill": {"found_value": "15000"}, "line_no": 1},
    {"type": "QTY.003", "confidence": 0.3, "prefill": {"quantity": "4"}},
]


def _asked(number: int, plugin_version: str = "0.1.0", **overrides: Any) -> SuggestionRecorded:
    base: dict[str, Any] = {
        "suggestion_id": f"S{number}",
        "text": "Line 1 too cheap; four cartons hidden.",
        "locale": "en",
        "plugin_id": "text-to-finding",
        "plugin_version": plugin_version,
        "source": "heuristic",
        "model_version": "heuristic-2",
        "fallback_reason": "busy",
        "status": "ok",
        "duration_ms": 30,
        "candidates": CANDIDATES,
        "dropped": [{"index": 2, "type": "XYZ.001", "reason": "unknown_type"}],
    }
    return SuggestionRecorded.model_validate(base | overrides)


def _signed_with_suggestions() -> dict[str, Any]:
    failed: dict[str, Any] = {"source": None, "model_version": None, "fallback_reason": None}
    draft = complete(
        Draft.opened()
        .add(_asked(1))
        .add(_asked(2, status="timeout", candidates=[], dropped=[], **failed))
        .add(_asked(3, "0.2.0", source="model", model_version="m-5", fallback_reason=None))
    )
    used = {"type": "QTY.003", "suggestion": {"suggestion_id": "S3", "candidate": 1}}
    write(draft, {"kind": "findings_added", "findings": [used | {"fields": {"unit": "pcs"}}]})
    return frozen(draft)


def test_each_text_to_finding_plugin_is_counted_without_the_officers_words() -> None:
    report = build_report(_signed_with_suggestions(), taxonomy(), settings())

    (contribution,) = report.ai_contributions
    assert isinstance(contribution, TextToFindingContribution)
    assert contribution.model_dump() == {
        "plugin_id": "text-to-finding",
        "capability": "text_to_findings",
        "plugin_versions": ["0.1.0", "0.2.0"],
        "model_versions": ["heuristic-2", "m-5"],
        "suggestions": 3,
        "failed": 1,
        "candidates_offered": 4,
        "candidates_used": 1,
        "fallback_reasons": {"busy": 1},
    }
    (finding,) = report.findings
    assert finding.provenance == {
        "source": "text_to_finding",
        "suggestion_id": "S3",
        "candidate": 1,
    }
    assert "Line 1 too cheap" not in repr(report.stored())


def test_a_report_without_suggestions_is_the_report_builder_1_gave() -> None:
    stored = everything()
    as_one = stored | {"versions": stored["versions"] | {"report_builder": 1}}

    report = build_report(stored, taxonomy(), settings())
    two, one = report.stored(), build_report(as_one, taxonomy(), settings()).stored()

    assert (one.pop("report_builder_version"), two.pop("report_builder_version")) == (1, 2)
    assert {key: value for key, value in one.items() if key != "frozen_inputs_sha256"} == {
        key: value for key, value in two.items() if key != "frozen_inputs_sha256"
    }
    assert all(isinstance(item, AiContribution) for item in report.ai_contributions)


def test_builder_1_never_shows_suggestions() -> None:
    draft = complete(Draft.opened().add(_asked(1)))
    stored = frozen(draft)
    as_one = stored | {"versions": stored["versions"] | {"report_builder": 1}}

    report = BUILDERS[1](as_one, taxonomy(), settings())

    assert report.ai_contributions == []
    assert report.report_builder_version == 1


def test_a_revision_carries_the_suggestions_of_the_report_it_corrects() -> None:
    stored = _signed_with_suggestions()

    seeded = revision_of(_row(stored), "Corrected.").draft

    assert [item.id for item in seeded.suggestions] == ["S1", "S2", "S3"]
    assert seeded.findings[0].provenance.model_dump()["suggestion_id"] == "S3"


def test_a_report_signed_before_suggestions_existed_still_seeds_a_revision() -> None:
    stored = everything()
    older = stored | {
        "draft": {key: value for key, value in stored["draft"].items() if key != "suggestions"}
    }

    seeded = revision_of(_row(older), "Corrected.").draft

    assert seeded.suggestions == []
    assert [finding.id for finding in seeded.findings] == ["F1"]


def _row(frozen_inputs: dict[str, Any]) -> Any:
    """A signed report row, as far as ``revision_of`` reads one."""
    return SimpleNamespace(
        frozen_inputs=frozen_inputs, id="R-1", revision=1, report_sha256="0" * 64
    )
