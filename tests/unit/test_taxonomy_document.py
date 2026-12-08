from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from portorium.outcomes.taxonomy import CORRECTABLE_PATHS, NUMERIC_PATHS, TaxonomyDocument
from tests.factories import (
    category,
    correction,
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
    minimal["summary"] = text(
        "Undervaluation on line {line_no}", "Sous-évaluation, article {line_no}"
    )

    (kind,) = taxonomy(types=[minimal]).types

    assert (kind.fields, kind.conflicts, kind.keywords) == ([], [], {})
    assert (kind.correctable_from, kind.wco_ref) == ([], None)


def test_line_number_placeholder_needs_no_field() -> None:
    fields = [finding_field()]
    summary = text(
        "Problem on line {line_no}: {comment}", "Problème, article {line_no} : {comment}"
    )

    document = taxonomy(types=[finding_type(fields=fields, summary=summary, correctable_from=[])])

    assert document.types[0].summary["en"] == "Problem on line {line_no}: {comment}"


@pytest.mark.parametrize("keywords", [{}, {"en": []}, {"fr": ["prix"]}])
def test_keywords_may_be_empty_or_cover_only_some_languages(keywords: dict[str, Any]) -> None:
    document = taxonomy(types=[finding_type(keywords=keywords)])

    assert document.types[0].keywords == keywords


@pytest.mark.parametrize("path", sorted(CORRECTABLE_PATHS))
def test_any_direction_is_accepted_on_every_correctable_path(path: str) -> None:
    document = taxonomy(types=[finding_type(correctable_from=[correction(path)])])

    assert document.types[0].correctable_from[0].field == path


@pytest.mark.parametrize("direction", ["increase", "decrease"])
@pytest.mark.parametrize("path", sorted(NUMERIC_PATHS))
def test_numeric_paths_can_increase_or_decrease(path: str, direction: str) -> None:
    document = taxonomy(types=[finding_type(correctable_from=[correction(path, direction)])])

    assert document.types[0].correctable_from[0].direction == direction


def test_document_is_frozen() -> None:
    document = taxonomy()

    with pytest.raises(ValidationError, match="frozen"):
        document.languages = ["fr"]  # type: ignore[misc]


# --- structure -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("payload", "fragment"),
    [
        (taxonomy_payload(languages=[]), "at least 1 item"),
        (taxonomy_payload(languages=["eng", "fr"]), "pattern"),
        (taxonomy_payload(languages=["EN", "fr"]), "pattern"),
        (taxonomy_payload(categories=[]), "at least 1 item"),
        (taxonomy_payload(types=[]), "at least 1 item"),
        (taxonomy_payload(categories=[category("val")]), "pattern"),
        (taxonomy_payload(categories=[category("VALUES")]), "pattern"),
        (_one_type(code="VAL.1"), "pattern"),
        (_one_type(code="VAL-001"), "pattern"),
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
        "three-letter-language",
        "upper-case-language",
        "no-category",
        "no-type",
        "lower-case-category",
        "long-category",
        "short-type-number",
        "type-separator",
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
    ],
    ids=["language", "category", "type", "field", "option"],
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
def test_summary_may_only_name_the_types_fields_or_the_line(
    summary: dict[str, str], fragment: str
) -> None:
    _refused(_one_type(summary=summary), fragment)


def test_prefill_may_only_fill_the_types_own_fields() -> None:
    mapping = correction("line.customs_value", "increase", price="$found")

    _refused(
        _one_type(correctable_from=[mapping]),
        "type VAL.001: prefill names 'price', which is not one of its fields",
    )


@pytest.mark.parametrize(
    ("mapping", "fragment"),
    [
        (correction("line.weight"), "'line.customs_value'"),
        (correction("declaration.currency"), "'line.customs_value'"),
        (correction("line.customs_value", "up"), "'increase', 'decrease' or 'any'"),
        (
            correction("line.customs_value", "increase", found_value="$corrected"),
            "'\\$declared', '\\$found' or '\\$line_no'",
        ),
        (correction("line.customs_value", "increase", Value="$found"), "pattern"),
    ],
    ids=["unknown-line-path", "unknown-header-path", "unknown-direction", "unknown-source", "key"],
)
def test_malformed_correction_mapping_is_refused(mapping: dict[str, Any], fragment: str) -> None:
    _refused(_one_type(correctable_from=[mapping]), fragment)


@pytest.mark.parametrize("direction", ["increase", "decrease"])
@pytest.mark.parametrize(
    "path",
    sorted(set(CORRECTABLE_PATHS) - NUMERIC_PATHS),
)
def test_only_a_numeric_path_can_increase_or_decrease(path: str, direction: str) -> None:
    _refused(
        _one_type(correctable_from=[correction(path, direction)]),
        f"'{direction}' needs a numeric path, and {path} is not one",
    )


def test_correctable_paths_are_the_canonical_declaration_fields() -> None:
    assert set(CORRECTABLE_PATHS) == {
        "line.customs_value",
        "line.hs_code",
        "line.origin_country",
        "line.quantity",
        "line.unit",
        "line.description",
        "line.gross_weight_kg",
        "line.added",
        "line.removed",
        "declaration.origin_country",
        "declaration.regime_code",
        "declaration.importer",
        "declaration.exporter",
        "declaration.declarant",
        "declaration.fob_value",
        "declaration.cif_value",
    }
    assert set(NUMERIC_PATHS) == {
        "line.customs_value",
        "line.quantity",
        "line.gross_weight_kg",
        "declaration.fob_value",
        "declaration.cif_value",
    }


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


def _plain_type(code: str) -> dict[str, Any]:
    return finding_type(
        code, fields=[], correctable_from=[], summary=text("Found", "Constaté"), keywords={}
    )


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
