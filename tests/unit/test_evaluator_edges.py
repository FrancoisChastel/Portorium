"""Edge cases of the rule language that a mutation run showed were unpinned."""

from __future__ import annotations

from typing import Any

import pytest

from portorium.rules.evaluator import compare, evaluate_rules, validate_expression
from portorium.rules.expression import MAX_NODES, ComparisonOp, parse_expression
from portorium.rules.features import CATALOGUE, FeatureType
from tests.factories import comparison, declaration, line, rule

UNKNOWN = comparison("declarant.id", "equals", "DCL-1")
"""Unknown once the declaration has no declarant."""
FALSE = comparison("hs.chapter", "equals", "01")
TRUE = comparison("hs.chapter", "equals", "64")


def _not(child: dict[str, Any]) -> dict[str, Any]:
    return {"type": "not", "child": child}


def _any(*children: dict[str, Any]) -> dict[str, Any]:
    return {"type": "any_of", "children": list(children)}


def _all(*children: dict[str, Any]) -> dict[str, Any]:
    return {"type": "all_of", "children": list(children)}


def _fires(expression: dict[str, Any], **overrides: Any) -> bool:
    return bool(evaluate_rules([rule("R-1", expression)], declaration(**overrides)))


def _feature(path: str, **overrides: Any) -> Any:
    return CATALOGUE[path].compute(declaration(**overrides))


# --- three-valued logic --------------------------------------------------------------


@pytest.mark.parametrize(
    "expression",
    [
        UNKNOWN,
        _not(UNKNOWN),
        _not(_not(UNKNOWN)),
        _any(UNKNOWN, FALSE),
        _not(_any(UNKNOWN, FALSE)),
        _all(UNKNOWN, TRUE),
        _not(_all(UNKNOWN, TRUE)),
    ],
    ids=[
        "unknown",
        "not-unknown",
        "not-not-unknown",
        "any-of-unknown-false",
        "not-any-of-unknown-false",
        "all-of-unknown-true",
        "not-all-of-unknown-true",
    ],
)
def test_expression_whose_answer_depends_on_missing_data_never_fires(
    expression: dict[str, Any],
) -> None:
    assert _fires(expression, declarant=None) is False


def test_same_expressions_are_decided_once_the_data_is_present() -> None:
    assert _fires(UNKNOWN) is True
    assert _fires(_not(_not(UNKNOWN))) is True
    assert _fires(_not(_any(UNKNOWN, FALSE))) is False
    assert _fires(_not(_any(FALSE, FALSE))) is True


def test_a_definite_answer_is_not_hidden_by_an_unknown_sibling() -> None:
    assert _fires(_any(UNKNOWN, TRUE), declarant=None) is True
    assert _fires(_not(_all(UNKNOWN, FALSE)), declarant=None) is True


# --- comparison semantics ------------------------------------------------------------


def test_starts_with_and_contains_are_different_operators() -> None:
    assert _fires(comparison("importer.name", "contains", "trading")) is True
    assert _fires(comparison("importer.name", "starts_with", "trading")) is False
    assert _fires(comparison("importer.name", "starts_with", "acme")) is True
    assert _fires(comparison("hs.code", "contains", "0399")) is True
    assert _fires(comparison("hs.code", "starts_with", "0399")) is False


@pytest.mark.parametrize("value", [True, False])
def test_boolean_is_not_accepted_as_a_number(value: bool) -> None:
    expression = comparison("declaration.line_count", "equals", value)

    issues = validate_expression(parse_expression(expression))

    assert [issue.message for issue in issues] == [
        "A numeric feature can only be compared with a number."
    ]
    assert _fires(expression) is False
    assert compare(FeatureType.NUMBER, 1.0, ComparisonOp.EQUALS, value) is None


def test_boolean_inside_a_numeric_list_is_refused_by_the_language() -> None:
    assert compare(FeatureType.NUMBER, 1.0, ComparisonOp.IN, [1, 2]) is True
    with pytest.raises(ValueError, match="value"):
        parse_expression(comparison("declaration.line_count", "in", [True]))


# --- validation limits ---------------------------------------------------------------


def test_expression_with_more_nodes_than_allowed_is_reported() -> None:
    at_limit = _any(*[TRUE] * (MAX_NODES - 1))
    over_limit = _any(*[TRUE] * MAX_NODES)

    assert validate_expression(parse_expression(at_limit)) == []
    issues = validate_expression(parse_expression(over_limit))
    assert [issue.message for issue in issues] == [f"Expression has more than {MAX_NODES} nodes."]


# --- rule references -----------------------------------------------------------------


def test_negated_reference_reports_a_not_fired_trigger() -> None:
    silent = rule("R-SILENT", FALSE)
    watcher = rule("R-WATCH", {"type": "rule_ref", "rule_id": "R-SILENT", "negated": True})

    (hit,) = evaluate_rules([silent, watcher], declaration())

    assert hit.rule_id == "R-WATCH"
    assert [trigger.model_dump() for trigger in hit.triggers] == [
        {"field": "rule:R-SILENT", "op": "not_fired", "expected": True, "actual": "false"}
    ]


def test_plain_reference_reports_a_fired_trigger() -> None:
    loud = rule("R-LOUD", TRUE)
    watcher = rule("R-WATCH", {"type": "rule_ref", "rule_id": "R-LOUD"})

    hits = evaluate_rules([loud, watcher], declaration())

    assert [trigger.model_dump() for trigger in hits[1].triggers] == [
        {"field": "rule:R-LOUD", "op": "fired", "expected": True, "actual": "true"}
    ]


def test_negated_reference_to_a_rule_that_is_not_in_effect_does_not_fire() -> None:
    watcher = rule("R-WATCH", {"type": "rule_ref", "rule_id": "R-GONE", "negated": True})

    assert evaluate_rules([watcher], declaration()) == []


# --- features ------------------------------------------------------------------------


def test_dominant_line_tie_goes_to_the_lowest_line_number() -> None:
    tied = [
        line(2, hs_code="85171200", customs_value="700", origin_country="CN"),
        line(1, hs_code="64039900", customs_value="700", origin_country="VN"),
    ]

    assert _feature("hs.chapter", line_items=tied) == "64"
    assert _feature("origin.country", line_items=tied, origin_country=None) == "VN"


@pytest.mark.parametrize(
    ("fob", "cif", "expected"),
    [
        ("9000", "10000", 10000 / 9000),
        ("0", "10000", None),
        (None, "10000", None),
        ("9000", None, None),
    ],
    ids=["ratio", "zero-fob", "no-fob", "no-cif"],
)
def test_cif_to_fob_ratio_is_unknown_without_a_positive_fob(
    fob: str | None, cif: str | None, expected: float | None
) -> None:
    assert _feature("derived.cif_to_fob_ratio", fob_value=fob, cif_value=cif) == expected


def test_rule_on_the_ratio_does_not_fire_when_fob_is_zero() -> None:
    expression = comparison("derived.cif_to_fob_ratio", "greater_than", 1.05)

    assert _fires(expression) is True
    assert _fires(expression, fob_value="0") is False
    assert _fires(_not(expression), fob_value="0") is False


def test_lowest_line_value_per_kg_ignores_lines_without_weight() -> None:
    lines = [
        line(1, customs_value="1000", gross_weight_kg="100"),
        line(2, customs_value="300", gross_weight_kg="100"),
        line(3, customs_value="1", gross_weight_kg="0"),
    ]

    assert _feature("aggregated.min_line_value_per_kg", line_items=lines) == 3.0
    assert _feature("derived.value_per_kg", line_items=lines) == 1301 / 200
    weightless = [line(1, gross_weight_kg="0")]
    assert _feature("aggregated.min_line_value_per_kg", line_items=weightless) is None
    assert _feature("derived.value_per_kg", line_items=weightless) is None


@pytest.mark.parametrize(
    ("registered_on", "expected"),
    [
        ("2025-12-20", 5.0),
        ("2026-06-15", 0.0),
        ("2026-05-15", 1.0),
        ("2026-05-16", 0.0),
        ("2026-06-16", None),
        ("2027-01-01", None),
        (None, None),
    ],
    ids=["months", "same-day", "exact-month", "day-short", "day-after", "next-year", "unknown"],
)
def test_importer_age_is_whole_months_and_unknown_when_registered_after_the_declaration(
    registered_on: str | None, expected: float | None
) -> None:
    importer = {"id": "IMP-1", "name": "Acme Trading", "registered_on": registered_on}

    assert _feature("importer.age_months", importer=importer) == expected


def test_rule_on_importer_age_does_not_fire_for_a_registration_in_the_future() -> None:
    importer = {"id": "IMP-1", "name": "Acme Trading", "registered_on": "2026-12-01"}
    expression = comparison("importer.age_months", "less_than", 12)

    assert _fires(expression) is True
    assert _fires(expression, importer=importer) is False
