"""A correction proposes the finding types whose mappings match its path and its direction."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from portorium.errors import InvalidRequest
from portorium.inspections.corrections import (
    Change,
    candidates_for_correction,
    declared_value,
    found_value,
)
from portorium.outcomes.taxonomy import TaxonomyDocument
from tests.factories import (
    category,
    correction,
    declaration,
    finding_field,
    finding_type,
    line,
    line_field,
    taxonomy,
    taxonomy_payload,
    text,
)

EXAMPLE = TaxonomyDocument.model_validate(
    json.loads(
        (Path(__file__).parents[2] / "examples/taxonomy/findings-v1.json").read_text("utf-8")
    )
)
SNAPSHOT = declaration(
    origin_country="CN",
    line_items=[line(1), line(2, customs_value="2000", quantity=None, origin_country=None)],
)


def _ranked(change: Change, on: TaxonomyDocument = EXAMPLE) -> list[tuple[str, int]]:
    return [(item.type, item.rank) for item in candidates_for_correction(SNAPSHOT, change, on)]


CASES = [
    (Change("line.customs_value", 1, "15000"), [("VAL.001", 1)]),
    (Change("line.customs_value", 1, "8000.50"), [("VAL.002", 1)]),
    (Change("line.hs_code", 1, "64041990"), [("CLA.001", 1), ("CLA.002", 2), ("CLA.003", 3)]),
    (Change("line.quantity", 1, "900"), [("QTY.001", 1)]),
    (Change("line.quantity", 1, "1200"), [("QTY.002", 1)]),
    (Change("line.quantity", 2, "5"), []),
    (Change("line.origin_country", 1, "CN"), [("ORG.001", 1)]),
    (Change("line.origin_country", 2, "CN"), [("ORG.001", 1)]),
    (Change("declaration.origin_country", None, "VN"), [("ORG.001", 1)]),
    (Change("declaration.regime_code", None, "IM7"), [("PRC.006", 1)]),
    (Change("line.description", 1, "Synthetic footwear"), [("QTY.004", 1)]),
    (Change("line.unit", 1, "kg"), [("QTY.005", 1)]),
    (Change("line.added", 3), [("QTY.003", 1)]),
    (Change("line.removed", 2), []),
    (Change("declaration.importer", None, "Other Trading"), []),
    (Change("declaration.cif_value", None, "12000"), []),
]


@pytest.mark.parametrize(("change", "expected"), CASES, ids=[c.path for c, _ in CASES])
def test_candidates_match_the_path_and_the_direction(
    change: Change, expected: list[tuple[str, int]]
) -> None:
    assert _ranked(change) == expected


def test_a_mapping_on_the_direction_ranks_before_one_on_any_change() -> None:
    """VAL.003 comes first in the taxonomy, but VAL.001 is mapped on a rise specifically."""
    any_change = finding_type(
        "VAL.003",
        correctable_from=[correction("line.customs_value", "any", line_no="$line_no")],
    )
    document = taxonomy_payload()
    document["types"] = [any_change, *document["types"]]

    ranked = _ranked(Change("line.customs_value", 1, "15000"), TaxonomyDocument(**document))

    assert ranked == [("VAL.001", 1), ("VAL.003", 2)]


def test_a_candidate_is_pre_filled_from_the_correction() -> None:
    (candidate,) = candidates_for_correction(
        SNAPSHOT, Change("line.customs_value", 1, "15000"), taxonomy()
    )

    assert (candidate.line_no, candidate.prefill) == (
        1,
        {"declared_value": "10000", "found_value": "15000"},
    )


def test_a_value_that_does_not_fit_its_field_is_left_for_the_officer() -> None:
    """A declared description of 300 characters does not fit a short string field."""
    described = finding_type(
        "QTY.004",
        fields=[
            line_field(),
            finding_field("declared_description", type="string", required=True),
            finding_field("observed_description", type="text", required=True),
        ],
        summary=text("Line {line_no}", "Article {line_no}"),
        correctable_from=[
            correction(
                "line.description",
                line_no="$line_no",
                declared_description="$declared",
                observed_description="$found",
            )
        ],
    )
    document = taxonomy(types=[described], categories=[category("QTY")])
    snapshot = declaration(line_items=[line(1, description="x" * 300)])

    (candidate,) = candidates_for_correction(
        snapshot, Change("line.description", 1, "Shoes"), document
    )

    assert candidate.prefill == {"observed_description": "Shoes"}


def test_values_of_a_correction_are_stored_in_canonical_form() -> None:
    snapshot = declaration(line_items=[line(1, customs_value="10000.5000")])

    (candidate,) = candidates_for_correction(
        snapshot, Change("line.customs_value", 1, "15000.00"), taxonomy()
    )

    assert candidate.prefill == {"declared_value": "10000.5", "found_value": "15000"}
    assert found_value(Change("line.customs_value", 1, "1.5E+4")) == "15000"


def test_the_declared_value_is_read_from_the_declaration() -> None:
    assert declared_value(SNAPSHOT, Change("line.customs_value", 2, "1")) == "2000"
    assert declared_value(SNAPSHOT, Change("line.quantity", 2, "1")) is None
    assert declared_value(SNAPSHOT, Change("declaration.importer", None, "X")) == "Acme Trading"
    assert declared_value(SNAPSHOT, Change("declaration.fob_value", None, "1")) == "9000"


REFUSED: list[tuple[Change, str]] = [
    (Change("line.customs_value", 9, "1"), "no line 9"),
    (Change("line.customs_value", None, "1"), "no line None"),
    (Change("declaration.origin_country", 1, "VN"), "not of a line"),
    (Change("line.customs_value", 1, "10000.00"), "nothing to correct"),
    (Change("line.origin_country", 1, "VN"), "nothing to correct"),
    (Change("line.customs_value", 1, "-5"), "does not fit"),
    (Change("line.customs_value", 1, "-0"), "does not fit"),
    (Change("line.customs_value", 1, "1E+3000000"), "does not fit"),
    (Change("declaration.cif_value", None, "1E+999999999"), "does not fit"),
    (Change("line.customs_value", 1, "ten"), "does not fit"),
    (Change("line.hs_code", 1, "64-03"), "does not fit"),
    (Change("line.origin_country", 1, "vn"), "does not fit"),
    (Change("line.customs_value", 1, None), "needs the value found"),
    (Change("line.added", 1), "does not use"),
    (Change("line.added", None), "does not use"),
    (Change("line.removed", 1, "x"), "takes no value"),
    (Change("line.removed", 7), "no line 7"),
]


@pytest.mark.parametrize(("change", "message"), REFUSED, ids=[m for _, m in REFUSED])
def test_a_correction_the_declaration_does_not_allow_is_refused(
    change: Change, message: str
) -> None:
    with pytest.raises(InvalidRequest, match=message):
        candidates_for_correction(SNAPSHOT, change, EXAMPLE)
