"""A stored snapshot must read back as the declaration it was taken from.

A decision stores ``declaration.model_dump(mode="json")`` for ever. Resubmission compares it with
the incoming declaration through the model, and verification replays it, so every declaration the
model accepts must survive the trip: same value, same dump.
"""

from __future__ import annotations

import random
from typing import Any

import pytest
from pydantic import AnyUrl, ValidationError

from portorium.decisions.service import stored_snapshot
from portorium.declarations.models import (
    MAX_REFERENCE_LENGTH,
    Declaration,
    DeclarationDocument,
    DocumentKind,
)
from portorium.errors import InvalidRequest
from tests.factories import declaration, document, line
from tests.golden.snapshot import read_snapshot, snapshot_paths

PREFIX = "https://files.example/"
FUZZ_CASES = 3000
FUZZ_SCHEMES = [
    "https://",
    "HTTPS:",
    "https://files.example/",
    "urn:",
    "URN:uuid:",
    "s3://",
    "x-a+b.c:",
    "foo:",
    "file://",
]
FUZZ_ALPHABET = [
    *"abAB01/:@?#&=%.-_~+ \\[]{}<>|^`\"'",
    "\N{LATIN SMALL LETTER E WITH ACUTE}",
    "\N{LATIN SMALL LETTER U WITH DIAERESIS}",
    "\N{CJK UNIFIED IDEOGRAPH-6F22}",
    "\N{PAGE FACING UP}",
    "\t",
    "\n",
    "\x00",
    "\x7f",
    "\N{RIGHT-TO-LEFT OVERRIDE}",
    "%2f",
    "%00",
    "..",
    "//",
    "xn--",
]


def _assert_round_trip(parsed: Declaration) -> None:
    dumped = parsed.model_dump(mode="json")

    again = Declaration.model_validate(dumped)

    assert again == parsed
    assert again.model_dump(mode="json") == dumped


def _factory_variants() -> list[Any]:
    full = document(
        kind="certificate_of_origin",
        number="\N{RIGHT-TO-LEFT MARK}CO 2026/0042",
        issuer="Chamber of Commerce",
        reference="urn:uuid:6e8bc430-9c3a-11d9-9669-0800200c9a66",
        sha256="9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
    )
    respelled = {
        "registered_at": "2026-06-15T12:30:00+03:00",
        "fob_value": 9000.0,
        "cif_value": "10000.00",
        "line_items": [line(customs_value=10000.0, gross_weight_kg="500.0")],
    }
    variants = {
        "default": {},
        "no-optional-parties": {"declarant": None, "exporter": None, "regime_code": None},
        "respelled": respelled,
        "several-lines": {"line_items": [line(1), line(2, hs_code="85171300"), line(3)]},
        "documents": {"documents": [document(), full, {"kind": "other", "number": "X"}]},
        "documents-respelled": {
            "documents": [document(date=1781049600, reference=PREFIX + "a/../D-1/ inv\t.pdf")]
        },
    }
    return [pytest.param(overrides, id=name) for name, overrides in variants.items()]


def _golden_declarations() -> list[Any]:
    return [
        pytest.param(row["declaration"], id=f"{path.stem}:{row['id'][:8]}")
        for path in snapshot_paths()
        for row in read_snapshot(path)["tables"]["decisions"]
    ]


def _references_at_the_limit() -> list[Any]:
    units = {
        "space": (" ", 3),
        "accent": ("\N{LATIN SMALL LETTER E WITH ACUTE}", 6),
        "cjk": ("\N{CJK UNIFIED IDEOGRAPH-6F22}", 9),
        "emoji": ("\N{PAGE FACING UP}", 12),
    }
    cases = []
    for name, (unit, encoded) in units.items():
        room = MAX_REFERENCE_LENGTH - len(PREFIX)
        count = room // encoded
        cases.append(pytest.param(PREFIX + unit * count + "x" * (room - count * encoded), id=name))
    host = "https://b\N{LATIN SMALL LETTER U WITH DIAERESIS}cher.example/"
    cases.append(pytest.param(host + "d" * (MAX_REFERENCE_LENGTH - len(host) - 7), id="idn-host"))
    return cases


@pytest.mark.parametrize("overrides", _factory_variants())
def test_declarations_built_by_the_factories_read_back_unchanged(overrides: dict[str, Any]) -> None:
    _assert_round_trip(declaration(**overrides))


@pytest.mark.parametrize("stored", _golden_declarations())
def test_declarations_stored_by_earlier_releases_read_back_unchanged(
    stored: dict[str, Any],
) -> None:
    _assert_round_trip(Declaration.model_validate(stored))


@pytest.mark.parametrize("reference", _references_at_the_limit())
def test_references_at_the_length_limit_read_back_unchanged(reference: str) -> None:
    parsed = declaration(documents=[document(reference=reference)])

    assert len(str(parsed.documents[0].reference)) <= MAX_REFERENCE_LENGTH
    _assert_round_trip(parsed)


def test_every_reference_the_model_accepts_reads_back_unchanged() -> None:
    generator = random.Random(7)  # noqa: S311 - a reproducible test sequence, not a secret
    accepted = 0
    for _ in range(FUZZ_CASES):
        length = generator.randint(0, 30)
        reference = generator.choice(FUZZ_SCHEMES) + "".join(
            generator.choice(FUZZ_ALPHABET) for _ in range(length)
        )
        try:
            parsed = declaration(documents=[document(reference=reference)])
        except ValidationError:
            continue
        accepted += 1
        _assert_round_trip(parsed)

    assert accepted > FUZZ_CASES // 4


# --- the guard before a snapshot is stored -------------------------------------------------


def test_stored_snapshot_is_the_json_dump_of_the_declaration() -> None:
    parsed = declaration(documents=[document()])

    assert stored_snapshot(parsed) == parsed.model_dump(mode="json")


def test_declaration_that_would_not_read_back_unchanged_is_never_stored() -> None:
    # Bypasses validation, as a regression in the model or in pydantic would.
    too_long = AnyUrl(PREFIX + "x" * MAX_REFERENCE_LENGTH)
    invoice = DeclarationDocument.model_construct(
        kind=DocumentKind.INVOICE, number="INV-1", reference=too_long
    )
    unstable = Declaration.model_construct(**(dict(declaration()) | {"documents": [invoice]}))

    with pytest.raises(InvalidRequest):
        stored_snapshot(unstable)
