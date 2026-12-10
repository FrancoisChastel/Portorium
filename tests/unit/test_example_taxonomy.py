"""The example finding taxonomy shipped under ``examples/taxonomy``."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

import pytest

from portorium.outcomes.taxonomy import FindingField, FindingType, TaxonomyDocument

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
        ("declaration.origin_country", "any", {"ORG.001"}),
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


def _type(example: TaxonomyDocument, code: str) -> FindingType:
    (kind,) = [kind for kind in example.types if kind.code == code]
    return kind


def _field(example: TaxonomyDocument, code: str, name: str) -> FindingField:
    (field,) = [field for field in _type(example, code).fields if field.name == name]
    return field


def test_types_about_one_line_record_it_and_corrections_fill_it(example: TaxonomyDocument) -> None:
    line_level = {kind.code for kind in example.types if kind.is_line_level}
    optional = {
        kind.code
        for kind in example.types
        for f in kind.fields
        if f.type == "line" and not f.required
    }

    assert line_level == {
        "VAL.001",
        "VAL.002",
        "CLA.001",
        "CLA.002",
        "CLA.003",
        "CLA.004",
        "ORG.001",
        "QTY.001",
        "QTY.002",
        "QTY.003",
        "QTY.004",
        "QTY.005",
    }
    assert optional == {"ORG.001", "QTY.003"}
    assert _type(example, "VAL.002").correctable_from[0].prefill["line_no"] == "$line_no"


def test_valuation_estimates_name_a_method_of_the_valuation_agreement(
    example: TaxonomyDocument,
) -> None:
    methods = [
        "transaction_value",
        "identical_goods",
        "similar_goods",
        "deductive",
        "computed",
        "fallback",
    ]
    bases = [_field(example, code, "basis_of_estimate") for code in ("VAL.001", "VAL.002")]
    alternative = _field(example, "VAL.006", "alternative_method_used")
    wording = " ".join(
        text
        for kind in example.types
        if kind.category == "VAL"
        for text in (*kind.description.values(), *kind.keywords.get("en", []))
    ).lower()

    assert [(basis.type, [o.value for o in basis.options]) for basis in bases] == [
        ("enum", methods)
    ] * 2
    assert (alternative.type, [o.value for o in alternative.options]) == ("enum", methods[1:])
    assert "market" not in wording
    assert "marché" not in wording


def test_yes_no_questions_are_answered_with_a_choice(example: TaxonomyDocument) -> None:
    obtained = _field(example, "VAL.007", "genuine_invoice_obtained")
    questions = [
        (kind.code, field.name)
        for kind in example.types
        for field in kind.fields
        if field.label["en"].endswith("?") and field.type != "enum"
    ]

    assert [(o.value, o.label["fr"]) for o in obtained.options] == [("yes", "Oui"), ("no", "Non")]
    assert questions == []


def test_unit_corrections_fill_text_fields(example: TaxonomyDocument) -> None:
    kinds = {_field(example, "QTY.005", name).type for name in ("declared_unit", "correct_unit")}

    assert kinds == {"string"}


def test_french_summaries_put_no_elidable_word_before_a_value(example: TaxonomyDocument) -> None:
    elidable = re.compile(r"\b(de|le|la|que|ne|se|ce|je|me|te) \{")

    offending = [kind.code for kind in example.types if elidable.search(kind.summary["fr"])]

    assert offending == []


E_ACUTE = chr(0xE9)
GENERIC = {
    "documents",
    "other",
    "autre",
    "trop bas",
    "manque",
    "hidden",
    "cach" + E_ACUTE,
    "not declared",
    "non d" + E_ACUTE + "clar" + E_ACUTE,
}
"""Words or phrases that say nothing of a finding on their own, and drew unrelated sentences."""


def test_no_search_word_is_a_single_generic_word(example: TaxonomyDocument) -> None:
    generic = GENERIC

    found = [
        (kind.code, word)
        for kind in example.types
        for words in kind.keywords.values()
        for word in words
        if word.casefold() in generic
    ]

    assert found == []


def test_everyday_words_find_their_type(example: TaxonomyDocument) -> None:
    words = {kind.code: {w for ws in kind.keywords.values() for w in ws} for kind in example.types}

    assert {"undervalued", "too cheap"} <= words["VAL.001"]
    assert {"hidden goods", "goods not declared", "smuggled", "compartment"} <= words["QTY.003"]
    assert {"cash not declared", "currency not declared"} <= words["SEC.005"]
    assert {"unsigned", "non sign\u00e9"} <= words["PRC.003"]
    assert {"do not match", "ne concordent pas"} <= words["PRC.002"]
