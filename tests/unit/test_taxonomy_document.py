from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from portorium.outcomes.taxonomy import MAX_REPORTED_PROBLEMS, TaxonomyDocument
from tests.factories import (
    category,
    finding_field,
    finding_type,
    taxonomy,
    taxonomy_payload,
    text,
    undeclared_goods,
)


def _enum(name: str = "unit", options: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return finding_field(
        name,
        type="enum",
        required=True,
        label=text("Unit", "Unité"),
        options=[{"value": "kg", "label": text("kg", "kg")}] if options is None else options,
    )


def _one_type(**overrides: Any) -> dict[str, Any]:
    """A document whose only type is ``finding_type`` with ``overrides``."""
    return taxonomy_payload(types=[finding_type(**overrides)])


def _plain_type(code: str) -> dict[str, Any]:
    """A type with no field, no correction and no line."""
    return finding_type(
        code, fields=[], correctable_from=[], summary=text("Found", "Constaté"), keywords={}
    )


def _refused(payload: dict[str, Any], fragment: str) -> None:
    with pytest.raises(ValidationError, match=fragment):
        TaxonomyDocument.model_validate(payload)


# --- a valid document ----------------------------------------------------------------


def test_valid_document_keeps_its_languages_categories_and_types() -> None:
    document = taxonomy()

    assert document.languages == ["en", "fr"]
    assert document.default_language == "en"
    assert [c.code for c in document.categories] == ["VAL", "QTY"]
    assert [t.code for t in document.types] == ["VAL.001", "VAL.002", "QTY.003"]
    assert document.types[0].wco_ref is not None
    assert document.types[0].wco_ref.verified is False


def test_optional_parts_of_a_type_have_empty_defaults() -> None:
    minimal = finding_type()
    for key in ("fields", "conflicts", "keywords", "correctable_from", "wco_ref"):
        del minimal[key]
    minimal["summary"] = text("Undervaluation", "Sous-évaluation")

    (kind,) = taxonomy(types=[minimal]).types

    assert (kind.fields, kind.conflicts, kind.keywords) == ([], [], {})
    assert (kind.correctable_from, kind.wco_ref) == ([], None)


@pytest.mark.parametrize("keywords", [{}, {"en": []}, {"fr": ["prix"]}])
def test_keywords_may_be_empty_or_cover_only_some_languages(keywords: dict[str, Any]) -> None:
    document = taxonomy(types=[finding_type(keywords=keywords)])

    assert document.types[0].keywords == keywords


def test_document_is_frozen() -> None:
    document = taxonomy()

    with pytest.raises(ValidationError, match="frozen"):
        document.languages = ["fr"]  # type: ignore[misc]


# --- structure -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("payload", "fragment"),
    [
        (taxonomy_payload(languages=[]), "at least 1 item"),
        (taxonomy_payload(categories=[]), "at least 1 item"),
        (taxonomy_payload(types=[]), "at least 1 item"),
        (taxonomy_payload(categories=[category("val")]), "pattern"),
        (taxonomy_payload(categories=[category("VALUES")]), "pattern"),
        (_one_type(code="VAL.1"), "pattern"),
        (_one_type(code="VAL-001"), "pattern"),
        (_one_type(code="VAL.\u0660\u0660\u0661"), "pattern"),
        (_one_type(code="VAL.\uff10\uff10\uff11"), "pattern"),
        (_one_type(severity="critical"), "'none', 'low', 'medium' or 'high'"),
        (_one_type(fields=[finding_field("Comment")]), "pattern"),
        (_one_type(fields=[finding_field("comment", type="boolean")]), "'line' or 'text'"),
        (_one_type(fields=[finding_field("comment", required="maybe")]), "boolean"),
        (_one_type(wco_ref={"text": "WCO"}), "verified"),
        (_one_type(colour="red"), "Extra inputs are not permitted"),
        (taxonomy_payload(version=2), "Extra inputs are not permitted"),
    ],
    ids=[
        "no-language",
        "no-category",
        "no-type",
        "lower-case-category",
        "long-category",
        "short-type-number",
        "type-separator",
        "arabic-indic-digits",
        "full-width-digits",
        "unknown-severity",
        "field-name-case",
        "unknown-field-type",
        "required-not-a-boolean",
        "reference-without-verified",
        "unknown-type-key",
        "unknown-document-key",
    ],
)
def test_malformed_document_is_refused(payload: dict[str, Any], fragment: str) -> None:
    _refused(payload, fragment)


@pytest.mark.parametrize(
    ("payload", "fragment"),
    [
        (taxonomy_payload(languages=["en", "fr", "en"]), "language 'en' is declared twice"),
        (
            taxonomy_payload(categories=[category("VAL"), category("QTY"), category("VAL")]),
            "category code 'VAL' is used twice",
        ),
        (
            taxonomy_payload(types=[finding_type(), finding_type(), undeclared_goods()]),
            "type code 'VAL.001' is used twice",
        ),
        (
            _one_type(fields=[finding_field(), finding_field()]),
            "type VAL.001: field 'comment' is listed twice",
        ),
        (
            _one_type(
                fields=[
                    _enum(
                        options=[
                            {"value": "kg", "label": text("kg", "kg")},
                            {"value": "kg", "label": text("kilos", "kilos")},
                        ]
                    )
                ],
                correctable_from=[],
                summary=text("{unit}", "{unit}"),
            ),
            "field 'unit': option 'kg' is listed twice",
        ),
        (
            taxonomy_payload(
                types=[finding_type(conflicts=["VAL.002", "VAL.002"]), _plain_type("VAL.002")]
            ),
            "type VAL.001: it lists the conflict VAL.002 twice",
        ),
    ],
    ids=["language", "category", "type", "field", "option", "conflict"],
)
def test_duplicates_are_refused(payload: dict[str, Any], fragment: str) -> None:
    _refused(payload, fragment)


# --- references between parts --------------------------------------------------------


def test_type_must_belong_to_an_existing_category() -> None:
    orphan = undeclared_goods("SEC.001")

    _refused(
        taxonomy_payload(types=[finding_type(), orphan]),
        "type SEC.001: category 'SEC' does not exist",
    )


def test_type_code_must_start_with_its_category() -> None:
    _refused(_one_type(category="QTY"), "type VAL.001: its code must start with 'QTY.'")


def test_conflict_must_name_an_existing_type() -> None:
    _refused(
        _one_type(conflicts=["VAL.009"]), "type VAL.001 conflicts with VAL.009, which does not"
    )


def test_type_cannot_conflict_with_itself() -> None:
    _refused(_one_type(conflicts=["VAL.001"]), "type VAL.001: it cannot conflict with itself")


def test_conflicts_must_be_listed_on_both_types() -> None:
    one_sided = taxonomy_payload(
        types=[finding_type(conflicts=["VAL.002"]), _plain_type("VAL.002")]
    )

    _refused(one_sided, "type VAL.001 conflicts with VAL.002, but VAL.002 does not list VAL.001")


def test_symmetric_conflicts_are_accepted() -> None:
    document = taxonomy()

    assert [kind.conflicts for kind in document.types] == [["VAL.002"], ["VAL.001"], []]


def test_type_codes_take_ascii_digits_only() -> None:
    accepted = taxonomy(types=[_plain_type("VAL.909")])

    assert accepted.types[0].code == "VAL.909"


@pytest.mark.parametrize(
    ("summary", "fragment"),
    [
        (
            text("{declared_value} declared, {price} found", "{declared_value} déclarés"),
            "summary in 'en' names {price}, which is not one of its fields",
        ),
        (
            text("{declared_value} declared", "{valeur} déclarés"),
            "summary in 'fr' names {valeur}",
        ),
        (text("{declared_value declared", "{declared_value} déclarés"), "unmatched brace"),
        (text("declared}", "déclarés"), "unmatched brace"),
        (text("{} declared", "déclarés"), "names {}"),
    ],
    ids=["unknown-en", "unknown-fr", "unclosed", "unopened", "empty"],
)
def test_summary_may_only_name_the_types_fields(summary: dict[str, str], fragment: str) -> None:
    _refused(_one_type(summary=summary), fragment)


# --- fields --------------------------------------------------------------------------


def test_enum_field_needs_options() -> None:
    _refused(
        _one_type(fields=[_enum(options=[])], correctable_from=[], summary=text("x", "x")),
        "field 'unit': an enum field needs options",
    )


def test_only_an_enum_field_has_options() -> None:
    options = [{"value": "kg", "label": text("kg", "kg")}]

    _refused(
        _one_type(
            fields=[finding_field(options=options)], correctable_from=[], summary=text("x", "x")
        ),
        "field 'comment': only an enum field has options",
    )


# --- limits --------------------------------------------------------------------------


def _codes(prefix: str, count: int) -> list[str]:
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    return [f"{prefix}{letters[i // 26]}{letters[i % 26]}" for i in range(count)]


def test_up_to_32_categories_are_accepted_and_33_refused() -> None:
    categories = [category(code) for code in _codes("C", 33)]
    types = [_plain_type("CAA.001")]

    accepted = taxonomy(categories=categories[:32], types=types)

    assert len(accepted.categories) == 32
    _refused(taxonomy_payload(categories=categories, types=types), "at most 32 items")


def test_up_to_500_types_are_accepted_and_501_refused() -> None:
    types = [_plain_type(f"VAL.{number:03d}") for number in range(501)]

    accepted = taxonomy(types=types[:500])

    assert len(accepted.types) == 500
    _refused(taxonomy_payload(types=types), "at most 500 items")


def test_up_to_40_fields_per_type_are_accepted_and_41_refused() -> None:
    fields = [finding_field(f"note_{number}") for number in range(41)]
    summary = text("Found", "Constaté")

    accepted = taxonomy(
        types=[finding_type(fields=fields[:40], summary=summary, correctable_from=[])]
    )

    assert len(accepted.types[0].fields) == 40
    _refused(_one_type(fields=fields, summary=summary, correctable_from=[]), "at most 40 items")


def test_at_most_twenty_problems_are_reported_and_the_rest_are_counted() -> None:
    self_conflicting = [
        finding_type(
            f"VAL.{number:03d}",
            fields=[],
            correctable_from=[],
            conflicts=[f"VAL.{number:03d}"],
            summary=text("Found", "Constaté"),
        )
        for number in range(30)
    ]
    payload = taxonomy_payload(types=self_conflicting)
    payload["categories"][0]["label"] = {"en": "Valuation"}

    with pytest.raises(ValidationError) as refused:
        TaxonomyDocument.model_validate(payload)

    message = str(refused.value)
    assert message.count("cannot conflict with itself") == MAX_REPORTED_PROBLEMS
    assert "; and 11 more" in message
