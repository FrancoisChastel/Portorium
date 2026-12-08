"""``render`` gives the words for a report's codes, in the official language or as a courtesy."""

from __future__ import annotations

from typing import Any

import pytest

from portorium.configuration.document import SettingsDocument
from portorium.reports.builder import build_report
from portorium.reports.model import Report
from portorium.reports.render import (
    MISSING,
    RENDERER_VERSION,
    RENDERERS,
    LanguageNotEnabled,
    RenderedReport,
    UnknownRenderer,
    render,
)
from tests.factories import settings, settings_payload, taxonomy, text
from tests.inspection_drafts import Draft, write
from tests.report_inputs import complete, everything, frozen

E_ACUTE = "\u00e9"
ENGLISH = {
    "sentence": "Line 1: 10000 declared, 15000 found",
    "type": "Undervaluation",
    "category": "Category VAL",
    "control": "Physical examination",
    "scope": "Partial unloading",
    "checklist": ["Count the packages", "Check the seals"],
    "intelligence": "Document fraud",
    "field": "Declared value",
}
FRENCH = {
    "sentence": f"Article 1 : 10000 d{E_ACUTE}clar{E_ACUTE}s, 15000 constat{E_ACUTE}s",
    "type": f"Sous-{E_ACUTE}valuation",
    "category": f"Cat{E_ACUTE}gorie VAL",
    "control": "Visite physique",
    "scope": f"D{E_ACUTE}potage partiel",
    "checklist": ["Comptez les colis", f"V{E_ACUTE}rifiez les scell{E_ACUTE}s"],
    "intelligence": "Fraude documentaire",
    "field": f"Valeur d{E_ACUTE}clar{E_ACUTE}e",
}


@pytest.fixture(scope="module")
def report() -> Report:
    return build_report(everything(), taxonomy(), settings())


def _words(rendered: RenderedReport) -> dict[str, Any]:
    (finding,) = rendered.findings
    assert rendered.scope is not None
    assert rendered.intelligence is not None
    return {
        "sentence": finding.sentence,
        "type": finding.type.text,
        "category": finding.category.text,
        "control": rendered.control_instructed.text,
        "scope": rendered.scope.text,
        "checklist": [check.label for check in rendered.checklist],
        "intelligence": rendered.intelligence.category.text,
        "field": finding.fields[1].label,
    }


CASES = [
    ("en", "en", ENGLISH, True),
    ("en", "fr", FRENCH, False),
    ("fr", "fr", FRENCH, True),
    ("fr", "en", ENGLISH, False),
]


@pytest.mark.parametrize(
    ("official", "language", "words", "is_official"),
    CASES,
    ids=["english-official", "french-courtesy", "french-official", "english-courtesy"],
)
def test_render(
    report: Report, official: str, language: str, words: dict[str, Any], is_official: bool
) -> None:
    rendered = render(report, taxonomy(), settings(report_language=official), language)

    assert (rendered.language, rendered.official) == (language, is_official)
    assert _words(rendered) == words


def test_codes_and_what_the_officer_wrote_stay_as_they_are(report: Report) -> None:
    rendered = render(report, taxonomy(), settings(), "fr")

    assert rendered.control_instructed.code == "physical"
    assert [check.item for check in rendered.checklist] == ["packages", "seals"]
    assert rendered.intelligence is not None
    assert rendered.intelligence.note == "Same printer as last month."
    assert rendered.findings[0].fields[0].model_dump() == {
        "name": "line_no",
        "label": "Article",
        "value": "1",
        "text": "1",
        "left_for_risk_office": False,
    }


def _undeclared(**finding: Any) -> Report:
    draft = complete(Draft.opened())
    added = {"type": "QTY.003", "line_no": 2, "fields": {"unit": "pcs"}} | finding
    write(draft, {"kind": "findings_added", "findings": [added]})
    return build_report(frozen(draft), taxonomy(), settings())


@pytest.mark.parametrize(
    ("language", "sentence"),
    [
        ("en", f"{MISSING} pieces undeclared"),
        ("fr", f"{MISSING} pi\u00e8ces non d{E_ACUTE}clar{E_ACUTE}s"),
    ],
)
def test_an_enum_shows_its_option_label_and_a_missing_value_a_dash(
    language: str, sentence: str
) -> None:
    report = _undeclared(left_for_risk_office=["quantity"])

    (finding,) = render(report, taxonomy(), settings(), language).findings

    assert finding.sentence == sentence
    quantity = next(field for field in finding.fields if field.name == "quantity")
    assert (quantity.value, quantity.text, quantity.left_for_risk_office) == (None, None, True)


def _spanish_enabled() -> SettingsDocument:
    payload = settings_payload()
    enabled = {"enabled": ["en", "fr", "es"], "default": "en"}
    labels = payload["labels"] | {
        "control_types": payload["labels"]["control_types"]
        | {
            "physical": {
                "name": {"en": "Physical examination", "es": "Examen f\u00edsico"},
                "instruction": text("Examine the goods", "Visitez les marchandises"),
            }
        }
    }
    return SettingsDocument.model_validate(payload | {"languages": enabled, "labels": labels})


def test_a_text_missing_in_the_language_falls_back_to_the_report_language(report: Report) -> None:
    rendered = render(report, taxonomy(), _spanish_enabled(), "es")

    assert rendered.official is False
    assert rendered.control_instructed.text == "Examen f\u00edsico"
    assert rendered.checklist[0].label == "Count the packages"
    assert rendered.findings[0].type.text == "Undervaluation"


def test_a_code_without_a_label_is_shown_as_the_code(report: Report) -> None:
    payload = settings_payload()
    unlabelled = payload | {"labels": payload["labels"] | {"control_types": {}}}

    rendered = render(report, taxonomy(), SettingsDocument.model_validate(unlabelled), "en")

    assert rendered.control_instructed.model_dump() == {"code": "physical", "text": "physical"}


def test_only_an_enabled_language_renders(report: Report) -> None:
    with pytest.raises(LanguageNotEnabled):
        render(report, taxonomy(), settings(), "de")


def test_the_renderer_is_the_version_the_report_names(report: Report) -> None:
    versions = report.header.versions
    later = report.model_copy(
        update={
            "header": report.header.model_copy(
                update={"versions": versions.model_copy(update={"renderer": 99})}
            )
        }
    )

    assert versions.renderer == RENDERER_VERSION in RENDERERS
    assert render(report, taxonomy(), settings(), "en").renderer_version == RENDERER_VERSION
    with pytest.raises(UnknownRenderer):
        render(later, taxonomy(), settings(), "en")
