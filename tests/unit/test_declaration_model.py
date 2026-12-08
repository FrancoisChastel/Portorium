from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from portorium.declarations.models import Declaration
from tests.factories import declaration, declaration_payload, line

MAX_VERSION = 2**31 - 1


@pytest.mark.parametrize(
    "identifier",
    ["D-2026-000001", "A", "7", "OFF.01/annex:2", "x" * 64, "a_b-c.d/e:f"],
)
def test_identifiers_made_of_plain_characters_are_accepted(identifier: str) -> None:
    assert declaration(declaration_id=identifier).declaration_id == identifier


@pytest.mark.parametrize(
    "identifier",
    [
        "",
        " D-1",
        "D-1 ",
        "D 1",
        "D-1\n",
        "\tD-1",
        "D-1\N{ZERO WIDTH SPACE}",
        "D-1\N{NO-BREAK SPACE}",
        "D-\N{ARABIC-INDIC DIGIT ONE}",
        "-D1",
        ".D1",
        "D-1;",
        "x" * 65,
    ],
    ids=[
        "empty",
        "leading-space",
        "trailing-space",
        "inner-space",
        "newline",
        "tab",
        "zero-width-space",
        "no-break-space",
        "non-ascii-digit",
        "leading-hyphen",
        "leading-dot",
        "semicolon",
        "too-long",
    ],
)
def test_identifier_cannot_be_varied_with_whitespace_or_invisible_characters(
    identifier: str,
) -> None:
    with pytest.raises(ValidationError):
        declaration(declaration_id=identifier)


@pytest.mark.parametrize(
    "overrides",
    [
        {"office": "NBO "},
        {"regime_code": "IM 4"},
        {"importer": {"id": "IMP\N{ZERO WIDTH SPACE}1", "name": "Acme"}},
        {"container_ids": ["MSKU 1234567"]},
    ],
    ids=["office", "regime", "party-id", "container"],
)
def test_every_identifier_field_follows_the_same_rule(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Declaration.model_validate(declaration_payload(**overrides))


def test_version_is_bounded_by_what_the_database_column_can_hold() -> None:
    assert declaration(version=MAX_VERSION).version == MAX_VERSION
    with pytest.raises(ValidationError):
        declaration(version=MAX_VERSION + 1)
    with pytest.raises(ValidationError):
        declaration(version=0)


def test_dominant_line_tie_is_broken_by_the_lowest_line_number() -> None:
    lines = [
        line(3, hs_code="03000000", customs_value="500"),
        line(1, hs_code="01000000", customs_value="500"),
        line(2, hs_code="02000000", customs_value="499"),
    ]

    assert declaration(line_items=lines).dominant_line().line_no == 1


def _digits(zero: int, value: str) -> str:
    """The digits of ``value`` written in the script whose zero is the code point ``zero``."""
    return "".join(chr(zero + int(digit)) for digit in value)


@pytest.mark.parametrize(
    "hs_code",
    [
        _digits(0x0660, "640399"),  # Arabic-Indic digits
        _digits(0xFF10, "640399"),  # full-width digits
        _digits(0x0966, "640399"),  # Devanagari digits
    ],
)
def test_hs_code_accepts_only_ascii_digits(hs_code: str) -> None:
    with pytest.raises(ValidationError):
        declaration(line_items=[line(hs_code=hs_code)])


def test_hs_code_of_ascii_digits_is_accepted() -> None:
    accepted = declaration(line_items=[line(hs_code="640399")])

    assert accepted.line_items[0].hs_code == "640399"
