from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError

from portorium.declarations.models import MAX_REFERENCE_LENGTH, Declaration, DocumentKind
from tests.factories import declaration, declaration_payload, document

SHA256 = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"
PREFIX = "https://files.example/"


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


@pytest.mark.parametrize(
    "number",
    ["1", "x" * 64, "FA 2026/0042", "N\N{DEGREE SIGN} 12-é", "\N{ARABIC-INDIC DIGIT ONE}٢٣"],
    ids=["one-char", "64-chars", "spaces", "accents", "arabic-digits"],
)
def test_number_is_kept_as_printed(number: str) -> None:
    assert _with_document(number=number).documents[0].number == number


@pytest.mark.parametrize(
    "overrides",
    [
        {"kind": "bill_of_lading"},
        {"kind": "Invoice"},
        {"number": ""},
        {"number": "x" * 65},
        {"number": "INV-1\n"},
        {"number": "INV\t1"},
        {"number": "INV\x001"},
        {"number": "INV\x7f1"},
        {"number": "INV\x851"},
        {"number": "INV\x9f1"},
        {"date": "2026-13-01"},
        {"issuer": ""},
        {"issuer": "x" * 257},
        {"reference": "not a uri"},
        {"reference": "/declarations/D-1/invoice.pdf"},
        {"reference": "https://files.example/" + "x" * 2048},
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
        "number-newline",
        "number-tab",
        "number-nul",
        "number-del",
        "number-next-line",
        "number-c1-control",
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


@pytest.mark.parametrize(
    "reference",
    [
        "https://clerk:secret@files.example/D-1/invoice.pdf",
        "https://token@files.example/D-1/invoice.pdf",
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
    respelled = _with_document(reference="HTTPS://Files.Example/D-1/invoice.pdf")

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


def test_a_declaration_lists_at_most_200_documents() -> None:
    documents = [document(number=f"INV-{index}") for index in range(201)]

    assert len(declaration(documents=documents[:200]).documents) == 200
    with pytest.raises(ValidationError):
        declaration(documents=documents)


def test_documents_cannot_be_changed_after_validation() -> None:
    (found,) = _with_document().documents

    with pytest.raises(ValidationError, match="frozen"):
        found.number = "INV-2"  # type: ignore[misc]
