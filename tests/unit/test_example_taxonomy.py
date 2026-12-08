"""The example finding taxonomy shipped under ``examples/taxonomy``."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from portorium.outcomes.taxonomy import TaxonomyDocument

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "taxonomy" / "findings-v1.json"


@pytest.fixture(scope="module")
def example() -> TaxonomyDocument:
    return TaxonomyDocument.model_validate_json(EXAMPLE.read_text(encoding="utf-8"))


def _texts(document: TaxonomyDocument) -> Iterator[dict[str, str]]:
    for group in document.categories:
        yield from (group.label, group.description)
    for kind in document.types:
        yield from (kind.label, kind.description, kind.summary)
        for field in kind.fields:
            yield field.label
            if field.hint is not None:
                yield field.hint
            yield from (option.label for option in field.options)


def test_example_has_the_ten_categories_and_69_types(example: TaxonomyDocument) -> None:
    codes = [group.code for group in example.categories]
    per_category = {code: sum(t.category == code for t in example.types) for code in codes}

    assert codes == ["COMP", "VAL", "CLA", "ORG", "QTY", "PRO", "IPR", "SEC", "PRC", "BEH"]
    assert len(example.types) == 69
    assert per_category == {
        "COMP": 3,
        "VAL": 10,
        "CLA": 6,
        "ORG": 6,
        "QTY": 6,
        "PRO": 10,
        "IPR": 6,
        "SEC": 7,
        "PRC": 8,
        "BEH": 7,
    }


def test_example_is_in_english_by_default_and_complete_in_french(
    example: TaxonomyDocument,
) -> None:
    untranslated = [
        f"{kind.code}"
        for kind in example.types
        if kind.label["fr"] == kind.label["en"] or kind.description["fr"] == kind.description["en"]
    ] + [
        group.code
        for group in example.categories
        if group.label["fr"] == group.label["en"]
        or group.description["fr"] == group.description["en"]
    ]

    assert example.languages == ["en", "fr"]
    assert all(set(localized) == {"en", "fr"} for localized in _texts(example))
    assert untranslated == []


def test_every_type_can_be_found_by_keywords_in_both_languages(
    example: TaxonomyDocument,
) -> None:
    missing = [
        kind.code
        for kind in example.types
        if len(kind.keywords.get("en", [])) < 2 or len(kind.keywords.get("fr", [])) < 2
    ]

    assert missing == []


def test_every_reference_in_the_example_is_marked_to_verify(example: TaxonomyDocument) -> None:
    references = [kind.wco_ref for kind in example.types]

    assert all(reference is not None for reference in references)
    assert {reference.verified for reference in references if reference is not None} == {False}


def test_amounts_in_the_example_carry_no_currency_of_their_own(example: TaxonomyDocument) -> None:
    currency_fields = [
        (kind.code, field.type)
        for kind in example.types
        for field in kind.fields
        if "currency" in field.name
    ]
    mentions = [
        text for localized in _texts(example) for text in localized.values() if "USD" in text
    ]

    assert currency_fields == [("SEC.005", "string")]
    assert mentions == []


@pytest.mark.parametrize(
    ("path", "direction", "proposed"),
    [
        ("line.customs_value", "increase", {"VAL.001"}),
        ("line.customs_value", "decrease", {"VAL.002"}),
        ("line.hs_code", "any", {"CLA.001", "CLA.002", "CLA.003"}),
        ("line.origin_country", "any", {"ORG.001"}),
        ("line.quantity", "decrease", {"QTY.001"}),
        ("line.quantity", "increase", {"QTY.002"}),
        ("line.added", "any", {"QTY.003"}),
        ("line.description", "any", {"QTY.004"}),
        ("line.unit", "any", {"QTY.005"}),
        ("declaration.regime_code", "any", {"PRC.006"}),
    ],
)
def test_example_corrections_propose_the_expected_types(
    example: TaxonomyDocument, path: str, direction: str, proposed: set[str]
) -> None:
    matching = {
        kind.code
        for kind in example.types
        for mapping in kind.correctable_from
        if (mapping.field, mapping.direction) == (path, direction)
    }

    assert matching == proposed


def test_raising_a_line_value_prefills_the_line_and_both_values_only(
    example: TaxonomyDocument,
) -> None:
    (undervaluation,) = [kind for kind in example.types if kind.code == "VAL.001"]

    (mapping,) = undervaluation.correctable_from

    assert mapping.prefill == {
        "line_no": "$line_no",
        "declared_value": "$declared",
        "estimated_correct_value": "$found",
    }
