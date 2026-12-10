"""A finding's values are checked against the kind of their field and stored in one form."""

from __future__ import annotations

from typing import Any

import pytest

from portorium.inspections.values import FieldInput, field_value, paragraph_or_none
from portorium.outcomes.taxonomy import FindingField
from tests.factories import finding_field, text


def _field(kind: str, **overrides: Any) -> FindingField:
    if kind == "enum":
        overrides.setdefault("options", [{"value": "kg", "label": text("kg", "kg")}])
    return FindingField.model_validate(finding_field("value", type=kind, **overrides))


ACCEPTED: list[tuple[str, FieldInput, str]] = [
    ("string", "  HS 6403  ", "HS 6403"),
    ("text", "Two lines\nof text", "Two lines\nof text"),
    ("number", "-3.5", "-3.5"),
    ("number", 12, "12"),
    ("number", 2.5, "2.5"),
    ("number", "1.5E+3", "1500"),
    ("number", "-0", "0"),
    ("number", "-0.000", "0"),
    ("number", "1.50", "1.5"),
    ("amount", "15000.0000", "15000"),
    ("amount", "15000.10", "15000.1"),
    ("amount", "0", "0"),
    ("amount", "0.0001", "0.0001"),
    ("amount", "99999999999999999999", "99999999999999999999"),
    ("date", "2026-06-15", "2026-06-15"),
    ("enum", "kg", "kg"),
]


@pytest.mark.parametrize(("kind", "given", "stored"), ACCEPTED)
def test_a_value_is_stored_in_its_canonical_form(kind: str, given: FieldInput, stored: str) -> None:
    assert field_value(_field(kind), given) == stored


REFUSED: list[tuple[str, Any, str]] = [
    ("string", "two\nlines", "visible text"),
    ("string", "x" * 257, "visible text"),
    ("string", 5, "must be a text"),
    ("text", "\u200b\u200b", "visible text"),
    ("number", "twelve", "must be a number"),
    ("number", True, "must be a number"),
    ("number", "NaN", "finite"),
    ("number", "Infinity", "finite"),
    ("number", "1.00001", "4 decimals"),
    ("number", "1" * 21, "20 digits"),
    ("number", "1E+20", "20 digits"),
    ("number", "1E+3000000", "20 digits"),
    ("number", "1E+999999999", "20 digits"),
    ("number", "-1E+999999999", "20 digits"),
    ("number", "1E-999999999", "4 decimals"),
    ("number", 1e22, "20 digits"),
    ("amount", "-0.01", "negative"),
    ("amount", "-0", "negative"),
    ("amount", "-0.00", "negative"),
    ("date", "2026-02-30", "YYYY-MM-DD"),
    ("date", "20260615", "YYYY-MM-DD"),
    ("date", 20260615, "YYYY-MM-DD"),
    ("enum", "crates", "options"),
    ("line", 1, "cannot be given"),
]


@pytest.mark.parametrize(("kind", "given", "message"), REFUSED)
def test_a_value_that_does_not_fit_its_field_is_refused(
    kind: str, given: Any, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        field_value(_field(kind), given)


def test_text_from_a_plugin_is_kept_only_when_it_is_acceptable() -> None:
    assert paragraph_or_none("  A reason.  ") == "A reason."
    assert paragraph_or_none("bidi\u202etext") is None
    assert paragraph_or_none("   ") is None
