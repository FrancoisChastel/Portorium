"""Line-level types, correction mappings and what a correction may pre-fill."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, get_args

import pytest
from pydantic import ValidationError

from portorium.declarations.models import Declaration, LineItem
from portorium.outcomes.taxonomy import CORRECTABLE_PATHS, NUMERIC_PATHS, TaxonomyDocument
from tests.factories import (
    correction,
    finding_field,
    finding_type,
    line_field,
    taxonomy,
    taxonomy_payload,
    text,
)

LINE_PATHS = sorted(path for path in CORRECTABLE_PATHS if path.startswith("line."))
WHOLE_LINE_PATHS = ["line.added", "line.removed"]
VALUE_PATHS = sorted(set(CORRECTABLE_PATHS) - set(WHOLE_LINE_PATHS))
TEXT_PATHS = sorted(set(VALUE_PATHS) - NUMERIC_PATHS)


def _field(name: str, kind: str) -> dict[str, Any]:
    options = [{"value": "kg", "label": text("kg", "kg")}] if kind == "enum" else []
    return finding_field(name, type=kind, required=True, label=text(name, name), options=options)


def _with(path: str, mapping: dict[str, Any], *fields: dict[str, Any]) -> dict[str, Any]:
    """A document whose only type has ``fields`` (plus the line on a line path) and ``mapping``."""
    own = [line_field(), *fields] if path.startswith("line.") else list(fields)
    kind = finding_type(fields=own, summary=text("Found", "Constaté"), correctable_from=[mapping])
    return taxonomy_payload(types=[kind])


def _line_prefill(path: str) -> dict[str, str]:
    return {"line_no": "$line_no"} if path.startswith("line.") else {}


def _refused(payload: dict[str, Any], fragment: str) -> None:
    with pytest.raises(ValidationError, match=fragment):
        TaxonomyDocument.model_validate(payload)


# --- line-level types ----------------------------------------------------------------


def test_a_type_with_the_line_field_is_line_level_and_one_without_is_not() -> None:
    line_level, _, header = taxonomy(
        types=[
            finding_type(conflicts=["VAL.002"]),
            finding_type("VAL.002", conflicts=["VAL.001"]),
            finding_type(
                "QTY.001", fields=[], summary=text("Found", "Constaté"), correctable_from=[]
            ),
        ]
    ).types

    assert (line_level.is_line_level, header.is_line_level) == (True, False)


@pytest.mark.parametrize(
    ("fields", "fragment"),
    [
        ([finding_field("line_no", type="number")], "field 'line_no' must be of type line"),
        ([line_field(), finding_field("other_line", type="line")], "more than one line field"),
        ([finding_field("item", type="line")], "field 'item': a line field must be named line_no"),
    ],
    ids=["line-no-not-a-line", "two-line-fields", "line-field-misnamed"],
)
def test_the_line_has_exactly_one_source(fields: list[dict[str, Any]], fragment: str) -> None:
    kind = finding_type(fields=fields, summary=text("Found", "Constaté"), correctable_from=[])

    _refused(taxonomy_payload(types=[kind]), fragment)


def test_line_placeholder_is_refused_on_a_type_that_is_not_line_level() -> None:
    kind = finding_type(
        fields=[finding_field()],
        summary=text("Line {line_no}: {comment}", "Article {line_no} : {comment}"),
        correctable_from=[],
    )

    _refused(taxonomy_payload(types=[kind]), "names {line_no}, which is not one of its fields")


# --- paths and directions ------------------------------------------------------------


@pytest.mark.parametrize("path", sorted(CORRECTABLE_PATHS))
def test_any_direction_is_accepted_on_every_correctable_path(path: str) -> None:
    document = TaxonomyDocument.model_validate(_with(path, correction(path, **_line_prefill(path))))

    assert document.types[0].correctable_from[0].field == path


@pytest.mark.parametrize("direction", ["increase", "decrease"])
@pytest.mark.parametrize("path", sorted(NUMERIC_PATHS))
def test_numeric_paths_can_increase_or_decrease(path: str, direction: str) -> None:
    mapping = correction(path, direction, **_line_prefill(path))

    document = TaxonomyDocument.model_validate(_with(path, mapping))

    assert document.types[0].correctable_from[0].direction == direction


@pytest.mark.parametrize("direction", ["increase", "decrease"])
@pytest.mark.parametrize("path", sorted(set(CORRECTABLE_PATHS) - NUMERIC_PATHS))
def test_only_a_numeric_path_can_increase_or_decrease(path: str, direction: str) -> None:
    mapping = correction(path, direction, **_line_prefill(path))

    _refused(_with(path, mapping), f"'{direction}' needs a numeric path, and {path} is not one")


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
    _refused(taxonomy_payload(types=[finding_type(correctable_from=[mapping])]), fragment)


def _is_amount(annotation: object) -> bool:
    """``Amount``, possibly optional: a ``Decimal`` inside ``Annotated`` and unions."""
    return annotation is Decimal or any(_is_amount(arg) for arg in get_args(annotation))


def _amount_paths(model: type[LineItem] | type[Declaration]) -> set[str]:
    return {name for name, info in model.model_fields.items() if _is_amount(info.annotation)}


def test_correctable_paths_are_the_canonical_declaration_fields() -> None:
    # Identity, routing and structure: an officer does not correct these.
    not_correctable = {
        "declaration_id",
        "version",
        "office",
        "flow",
        "registered_at",
        "currency",
        "container_ids",
        "line_items",
        # Checked off during an inspection (P2), not corrected through a finding type.
        "documents",
    }
    line_fields = set(LineItem.model_fields) - {"line_no"}
    header_fields = set(Declaration.model_fields) - not_correctable

    expected = (
        {f"line.{name}" for name in line_fields}
        | {"line.added", "line.removed"}
        | {f"declaration.{name}" for name in header_fields}
    )
    numeric = {f"line.{name}" for name in _amount_paths(LineItem)} | {
        f"declaration.{name}" for name in _amount_paths(Declaration)
    }

    assert set(CORRECTABLE_PATHS) == expected
    assert set(NUMERIC_PATHS) == numeric


# --- what a correction may pre-fill ---------------------------------------------------


def test_prefill_may_only_fill_the_types_own_fields() -> None:
    mapping = correction("line.customs_value", "increase", line_no="$line_no", price="$found")

    _refused(
        taxonomy_payload(types=[finding_type(correctable_from=[mapping])]),
        "type VAL.001: prefill names 'price', which is not one of its fields",
    )


@pytest.mark.parametrize("path", LINE_PATHS)
def test_a_line_correction_proposes_a_line_level_type_and_fills_its_line(path: str) -> None:
    header = finding_type(
        fields=[finding_field()],
        summary=text("Found", "Constaté"),
        correctable_from=[correction(path)],
    )
    unfilled = finding_type(correctable_from=[correction(path)], summary=text("Found", "Constaté"))
    fragment = f"a correction on {path} must fill line_no from \\$line_no"

    _refused(taxonomy_payload(types=[header]), fragment)
    _refused(taxonomy_payload(types=[unfilled]), fragment)


@pytest.mark.parametrize("path", sorted(set(CORRECTABLE_PATHS) - set(LINE_PATHS)))
def test_line_number_comes_only_from_a_line_correction(path: str) -> None:
    mapping = correction(path, line_no="$line_no")
    kind = finding_type(summary=text("Found", "Constaté"), correctable_from=[mapping])

    _refused(taxonomy_payload(types=[kind]), f"{path} has no line, so \\$line_no cannot be used")


@pytest.mark.parametrize(
    ("path", "source"),
    [
        ("line.added", "$declared"),
        ("line.removed", "$found"),
        ("line.added", "$found"),
        ("line.removed", "$declared"),
    ],
)
def test_an_added_or_removed_line_fills_nothing_but_its_number(path: str, source: str) -> None:
    mapping = correction(path, line_no="$line_no", note=source)

    _refused(
        _with(path, mapping, _field("note", "text")), f"only \\$line_no can be taken from {path}"
    )


@pytest.mark.parametrize("kind", ["number", "amount"])
@pytest.mark.parametrize("path", sorted(NUMERIC_PATHS))
def test_numeric_value_fills_a_number_or_amount_field(path: str, kind: str) -> None:
    mapping = correction(path, value="$found", **_line_prefill(path))

    document = TaxonomyDocument.model_validate(_with(path, mapping, _field("value", kind)))

    assert document.types[0].correctable_from[0].prefill["value"] == "$found"


@pytest.mark.parametrize("kind", ["string", "text", "date"])
@pytest.mark.parametrize("path", sorted(NUMERIC_PATHS))
def test_numeric_value_never_fills_another_kind_of_field(path: str, kind: str) -> None:
    mapping = correction(path, value="$declared", **_line_prefill(path))

    _refused(_with(path, mapping, _field("value", kind)), "needs a number or amount field")


@pytest.mark.parametrize(
    ("path", "fragment"),
    [("line.customs_value", "needs a number or amount field"), ("line.hs_code", "needs a string")],
)
def test_a_declared_or_found_value_never_fills_the_line_field(path: str, fragment: str) -> None:
    mapping = correction(path, line_no="$found")

    _refused(_with(path, mapping), fragment)


@pytest.mark.parametrize("kind", ["string", "text"])
@pytest.mark.parametrize("path", TEXT_PATHS)
def test_text_value_fills_a_string_or_text_field(path: str, kind: str) -> None:
    mapping = correction(path, value="$declared", **_line_prefill(path))

    document = TaxonomyDocument.model_validate(_with(path, mapping, _field("value", kind)))

    assert document.types[0].correctable_from[0].prefill["value"] == "$declared"


@pytest.mark.parametrize("kind", ["number", "amount", "date"])
@pytest.mark.parametrize("path", TEXT_PATHS)
def test_text_value_never_fills_another_kind_of_field(path: str, kind: str) -> None:
    mapping = correction(path, value="$found", **_line_prefill(path))

    _refused(_with(path, mapping, _field("value", kind)), "needs a string or text field")


@pytest.mark.parametrize("source", ["$declared", "$found"])
@pytest.mark.parametrize("path", ["line.unit", "line.quantity", "declaration.regime_code"])
def test_an_enum_field_is_never_prefilled(path: str, source: str) -> None:
    mapping = correction(path, unit=source, **_line_prefill(path))

    _refused(_with(path, mapping, _field("unit", "enum")), "an enum field is never pre-filled")


def test_line_number_fills_only_the_line_field() -> None:
    mapping = correction("line.customs_value", line_no="$line_no", note="$line_no")

    _refused(
        _with("line.customs_value", mapping, _field("note", "string")),
        "prefill of 'note' from \\$line_no on line.customs_value: needs a line field",
    )
