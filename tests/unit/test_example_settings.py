"""The example deployment settings shipped under ``examples/settings``."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from portorium.configuration.coverage import coverage_warnings
from portorium.configuration.document import SettingsDocument
from tests.factories import policy

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "settings" / "settings-v1.json"


@pytest.fixture(scope="module")
def example() -> SettingsDocument:
    return SettingsDocument.model_validate_json(EXAMPLE.read_text(encoding="utf-8"))


def _texts(document: SettingsDocument) -> Iterator[dict[str, str]]:
    for wording in [*document.labels.channels.values(), *document.labels.control_types.values()]:
        yield from (wording.name, wording.instruction)
    for settings in document.control_types.values():
        yield from (scope.label for scope in settings.physical_scopes)
        yield from (step.label for step in settings.checklist)
    yield from (category.label for category in document.intelligence_categories)


def test_example_speaks_english_and_french_and_reports_in_english(
    example: SettingsDocument,
) -> None:
    assert example.languages.enabled == ["en", "fr"]
    assert (example.languages.default, example.report_language) == ("en", "en")


def test_example_has_every_text_in_english_and_in_french(example: SettingsDocument) -> None:
    texts = list(_texts(example))

    assert len(texts) == 2 * (3 + 4) + 4 + 6 + 4 + 8 + 5
    assert all(set(text) == {"en", "fr"} for text in texts)
    assert [text["en"] for text in texts if text["fr"] == text["en"]] == []


def test_example_labels_and_configures_exactly_the_example_policy(
    example: SettingsDocument,
) -> None:
    """The test policy has the example policy's channels and control types."""
    assert coverage_warnings(example, policy()) == []
    assert example.labels.control_types["scanner"].name == {
        "en": "Scanner inspection",
        "fr": "Contrôle au scanner",
    }
    assert example.labels.control_types["scanner"].instruction == {
        "en": "Scan the goods",
        "fr": "Scannez les marchandises",
    }


def test_example_shows_the_sections_each_control_type_needs(example: SettingsDocument) -> None:
    sections = {code: settings.sections for code, settings in example.control_types.items()}

    assert sections == {
        "none": [],
        "documentary": ["documents"],
        "scanner": ["documents", "seals", "scanner_result"],
        "physical": ["documents", "seals", "physical_examination", "samples", "declarant_presence"],
    }
    assert [scope.id for scope in example.control_types["physical"].physical_scopes] == [
        "full_unloading",
        "partial_unloading",
        "door_examination",
        "selected_packages",
    ]


def test_every_control_type_that_inspects_has_a_standard_checklist(
    example: SettingsDocument,
) -> None:
    checklists = {
        code: [step.id for step in settings.checklist]
        for code, settings in example.control_types.items()
    }

    assert checklists == {
        "none": [],
        "documentary": [
            "invoice_values",
            "valuation_costs",
            "transport_document",
            "tariff_classification",
            "origin_documents",
            "licences",
        ],
        "scanner": [
            "seal_numbers",
            "image_matches_goods",
            "density_anomalies",
            "undeclared_goods",
        ],
        "physical": [
            "seals_intact",
            "package_count",
            "weight",
            "marks_and_numbers",
            "goods_match_description",
            "origin_marking",
            "prohibited_goods",
            "reseal",
        ],
    }


def test_every_checklist_item_applies_to_every_inspection_of_its_type(
    example: SettingsDocument,
) -> None:
    """Steps taken only sometimes, such as samples or a referral, belong to sections or to
    findings, not to the checklist, so every item can be ticked honestly."""
    physical = {step.id: step.label for step in example.control_types["physical"].checklist}

    assert physical["weight"] == {
        "en": "Weigh the goods or check the weight against the declaration.",
        "fr": "Pesez les marchandises ou vérifiez le poids déclaré.",
    }
    labels = [
        step.label["en"].lower()
        for settings in example.control_types.values()
        for step in settings.checklist
    ]
    assert [
        label for label in labels if label.startswith(("if ", "when ")) or " when " in label
    ] == []


def test_example_names_a_spot_check_of_packages_in_customs_french(
    example: SettingsDocument,
) -> None:
    (selected,) = [
        scope
        for scope in example.control_types["physical"].physical_scopes
        if scope.id == "selected_packages"
    ]

    assert selected.label == {
        "en": "Selected packages opened",
        "fr": "Ouverture de colis par sondage",
    }


def test_example_lists_intelligence_categories(example: SettingsDocument) -> None:
    assert [category.id for category in example.intelligence_categories] == [
        "smuggling_route",
        "new_modus_operandi",
        "suspicious_trader",
        "document_fraud",
        "other",
    ]
