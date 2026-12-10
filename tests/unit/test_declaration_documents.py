from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError

from portorium.declarations.models import MAX_REFERENCE_LENGTH, Declaration, DocumentKind
from tests.factories import declaration, declaration_payload, document

SHA256 = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"
PREFIX = "https://files.example/"

FORMAT_CHARACTERS = [
    "\u200b",  # zero width space
    "\u200c",  # zero width non-joiner
    "\u200d",  # zero width joiner
    "\u2060",  # word joiner
    "\ufeff",  # zero width no-break space (byte order mark)
    "\u202a",  # left-to-right embedding
    "\u202b",  # right-to-left embedding
    "\u202c",  # pop directional formatting
    "\u202d",  # left-to-right override
    "\u202e",  # right-to-left override
    "\u2066",  # left-to-right isolate
    "\u2067",  # right-to-left isolate
    "\u2068",  # first strong isolate
    "\u2069",  # pop directional isolate
    "\u2028",  # line separator
    "\u2029",  # paragraph separator
]
CONTROL_CHARACTERS = ["\x00", "\t", "\n", "\x1f", "\x7f", "\x85", "\x9f"]


def _with_document(**overrides: Any) -> Declaration:
    return declaration(documents=[document(**overrides)])


def _reference(unit: str, encoded: int, length: int) -> str:
    """A reference whose stored, percent-encoded form is exactly ``length`` characters long:
    as many ``unit`` (``encoded`` characters once encoded) as fit, then ASCII padding."""
    room = length - len(PREFIX)
    count = room // encoded
    return PREFIX + unit * count + "x" * (room - count * encoded)


def test_declaration_stored_before_documents_existed_validates_with_an_empty_list() -> None:
    stored = declaration_payload()
    stored.pop("documents", None)

    parsed = Declaration.model_validate(stored)

    assert parsed.documents == []
    assert parsed == declaration(documents=[])


def test_document_with_every_field_survives_a_round_trip_through_json() -> None:
    parsed = _with_document(
        kind="certificate_of_origin",
        number="CO 2026/0042",
        date="2026-06-01",
        issuer="Chamber of Commerce",
        reference="https://files.example/declarations/D-1/co.pdf",
        sha256=SHA256,
    )

    (found,) = parsed.documents
    assert (found.kind, found.date) == (DocumentKind.CERTIFICATE_OF_ORIGIN, date(2026, 6, 1))
    assert Declaration.model_validate(parsed.model_dump(mode="json")) == parsed


def test_a_document_needs_only_a_kind_and_a_number() -> None:
    (found,) = declaration(documents=[{"kind": "invoice", "number": "INV-1"}]).documents

    assert (found.date, found.issuer, found.reference, found.sha256) == (None, None, None, None)


@pytest.mark.parametrize("kind", [kind.value for kind in DocumentKind])
def test_every_listed_kind_is_accepted(kind: str) -> None:
    assert _with_document(kind=kind).documents[0].kind == kind


def test_kinds_are_the_closed_international_list() -> None:
    assert {kind.value for kind in DocumentKind} == {
        "invoice",
        "packing_list",
        "transport_document",
        "certificate_of_origin",
        "licence",
        "other",
    }


# --- number and issuer ---------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "1",
        "x" * 64,
        "FA 2026/0042",
        "N\N{DEGREE SIGN} 12-\N{LATIN SMALL LETTER E WITH ACUTE}",
        "\N{ARABIC-INDIC DIGIT ONE}\N{ARABIC-INDIC DIGIT TWO}\N{ARABIC-INDIC DIGIT THREE}",
        "\N{RIGHT-TO-LEFT MARK}\N{ARABIC LETTER FEH}-12",
        "INV\N{LEFT-TO-RIGHT MARK}-12",
    ],
    ids=["one-char", "64-chars", "spaces", "accents", "arabic-digits", "rtl-mark", "ltr-mark"],
)
@pytest.mark.parametrize("field", ["number", "issuer"])
def test_text_is_kept_as_printed(field: str, text: str) -> None:
    assert getattr(_with_document(**{field: text}).documents[0], field) == text


@pytest.mark.parametrize(
    "character",
    CONTROL_CHARACTERS + FORMAT_CHARACTERS,
    ids=[f"U+{ord(character):04X}" for character in CONTROL_CHARACTERS + FORMAT_CHARACTERS],
)
@pytest.mark.parametrize("field", ["number", "issuer"])
def test_text_with_control_or_invisible_formatting_characters_is_refused(
    field: str, character: str
) -> None:
    with pytest.raises(ValidationError):
        _with_document(**{field: f"INV{character}12"})


@pytest.mark.parametrize("text", [" ", "   ", "\N{NO-BREAK SPACE}", "\N{IDEOGRAPHIC SPACE}"])
@pytest.mark.parametrize("field", ["number", "issuer"])
def test_text_made_only_of_spaces_is_refused(field: str, text: str) -> None:
    with pytest.raises(ValidationError):
        _with_document(**{field: text})


@pytest.mark.parametrize(
    "overrides",
    [
        {"kind": "bill_of_lading"},
        {"kind": "Invoice"},
        {"number": ""},
        {"number": "x" * 65},
        {"date": "2026-13-01"},
        {"issuer": ""},
        {"issuer": "x" * 257},
        {"reference": "not a uri"},
        {"reference": "/declarations/D-1/invoice.pdf"},
        {"reference": PREFIX + "x" * MAX_REFERENCE_LENGTH},
        {"sha256": SHA256.upper()},
        {"sha256": SHA256[:-1]},
        {"sha256": SHA256[:-1] + "g"},
        {"pages": 3},
    ],
    ids=[
        "unknown-kind",
        "kind-in-capitals",
        "empty-number",
        "number-too-long",
        "impossible-date",
        "empty-issuer",
        "issuer-too-long",
        "reference-not-a-uri",
        "reference-relative",
        "reference-too-long",
        "sha256-uppercase",
        "sha256-too-short",
        "sha256-not-hex",
        "unknown-field",
    ],
)
def test_malformed_document_is_refused(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        _with_document(**overrides)


# --- reference -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "reference",
    [
        "https://clerk:secret@files.example/D-1/invoice.pdf",
        "https://secret@files.example/D-1/invoice.pdf",
        "HTTPS://clerk:secret@files.example/D-1/invoice.pdf",
        "ftp://clerk:secret@files.example/D-1/invoice.pdf",
        "s3://key:secret@bucket/D-1/invoice.pdf",
    ],
    ids=["user-and-password", "user-only", "capitals", "ftp", "other-scheme"],
)
def test_reference_with_credentials_is_refused_whatever_the_scheme(reference: str) -> None:
    with pytest.raises(ValidationError) as raised:
        _with_document(reference=reference)

    assert "secret" not in str(raised.value.errors(include_input=False))


@pytest.mark.parametrize(
    "reference",
    [
        "https://files.example/D-1/invoice.pdf?X-Amz-Signature=secret&X-Amz-Expires=300",
        "https://files.example/D-1/invoice.pdf?",
        "https://files.example/D-1/invoice.pdf#page=2",
        "https://files.example/D-1/invoice.pdf#",
        "urn:example:invoice?=secret",
        "urn:example:invoice#secret",
    ],
    ids=["signed-url", "empty-query", "fragment", "empty-fragment", "urn-query", "urn-fragment"],
)
def test_reference_with_a_query_string_or_a_fragment_is_refused(reference: str) -> None:
    with pytest.raises(ValidationError) as raised:
        _with_document(reference=reference)

    assert "secret" not in str(raised.value.errors(include_input=False))


@pytest.mark.parametrize(
    "reference",
    [
        "urn:uuid:6e8bc430-9c3a-11d9-9669-0800200c9a66",
        "https://files.example/D-1/invoice.pdf",
        "http://files.example/D-1/invoice.pdf",
        "s3://bucket/D-1/invoice.pdf",
    ],
)
def test_the_model_accepts_any_scheme_and_leaves_the_choice_to_the_deployment(
    reference: str,
) -> None:
    assert str(_with_document(reference=reference).documents[0].reference) == reference


def test_references_written_differently_but_equal_are_the_same_declaration() -> None:
    plain = _with_document(reference="https://files.example/D-1/invoice.pdf")
    respelled = _with_document(reference="HTTPS://Files.Example:443/D-1/./invoice.pdf")

    assert respelled == plain


@pytest.mark.parametrize(
    ("unit", "encoded"),
    [
        ("x", 1),
        (" ", 3),
        ("\N{LATIN SMALL LETTER E WITH ACUTE}", 6),
        ("\N{CJK UNIFIED IDEOGRAPH-6F22}", 9),
        ("\N{PAGE FACING UP}", 12),
    ],
    ids=["ascii", "space", "accent", "cjk", "emoji"],
)
def test_reference_length_is_measured_on_the_stored_form(unit: str, encoded: int) -> None:
    at_limit = _reference(unit, encoded, MAX_REFERENCE_LENGTH)
    over_limit = at_limit + "x"

    stored = str(_with_document(reference=at_limit).documents[0].reference)

    assert len(stored) == MAX_REFERENCE_LENGTH
    with pytest.raises(ValidationError):
        _with_document(reference=over_limit)


def test_short_reference_that_grows_past_the_limit_once_encoded_is_refused() -> None:
    reference = PREFIX + "a b" * 450

    assert len(reference) < MAX_REFERENCE_LENGTH
    with pytest.raises(ValidationError):
        _with_document(reference=reference)


# --- the list ------------------------------------------------------------------------


def test_a_declaration_lists_at_most_200_documents() -> None:
    documents = [document(number=f"INV-{index}") for index in range(201)]

    assert len(declaration(documents=documents[:200]).documents) == 200
    with pytest.raises(ValidationError):
        declaration(documents=documents)


@pytest.mark.parametrize(
    "twin",
    [
        document(),
        document(reference="HTTPS://Files.Example/declarations/D-2026-000001/invoice.pdf"),
    ],
    ids=["identical", "equal-once-normalised"],
)
def test_the_same_document_cannot_be_listed_twice(twin: dict[str, Any]) -> None:
    with pytest.raises(ValidationError, match="same document twice"):
        declaration(documents=[document(), document(kind="packing_list"), twin])


def test_documents_that_differ_in_any_field_are_distinct() -> None:
    documents = [document(), document(date="2026-06-11"), document(sha256=SHA256)]

    assert len(declaration(documents=documents).documents) == 3


def test_documents_keep_the_order_they_were_lodged_in() -> None:
    first, second = document(number="A"), document(number="B")

    assert declaration(documents=[first, second]) != declaration(documents=[second, first])


def test_documents_cannot_be_changed_after_validation() -> None:
    (found,) = _with_document().documents

    with pytest.raises(ValidationError, match="frozen"):
        found.number = "INV-2"  # type: ignore[misc]


# --- text elsewhere in the declaration ---------------------------------------------------


@pytest.mark.parametrize(
    "overrides",
    [
        {"importer": {"name": "Acme\x00Trading"}},
        {"line_items": [{**declaration_payload()["line_items"][0], "description": "Shoes\x00"}]},
        {"line_items": [{**declaration_payload()["line_items"][0], "unit": "pa\x00ir"}]},
    ],
    ids=["party-name", "line-description", "line-unit"],
)
def test_nul_character_is_refused_in_any_text(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        declaration(**overrides)
