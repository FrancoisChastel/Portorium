from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from portorium.rules.evaluator import evaluate_rules, validate_expression
from portorium.rules.expression import parse_expression, referenced_rule_ids
from tests.factories import comparison, declaration, line, rule


def fires(expression: dict[str, Any], **declaration_overrides: Any) -> bool:
    hits = evaluate_rules([rule("R-1", expression)], declaration(**declaration_overrides))
    return bool(hits)


@pytest.mark.parametrize(
    ("field", "op", "value", "expected"),
    [
        ("declaration.customs_value", "equals", 10000, True),
        ("declaration.customs_value", "not_equals", 10000, False),
        ("declaration.customs_value", "greater_than", 9999.5, True),
        ("declaration.customs_value", "greater_than_or_equals", 10000, True),
        ("declaration.customs_value", "less_than", 10000, False),
        ("declaration.customs_value", "less_than_or_equals", 10000, True),
        ("declaration.line_count", "in", [1, 2], True),
        ("declaration.line_count", "not_in", [1, 2], False),
        ("derived.value_per_kg", "equals", 20, True),
        ("importer.age_months", "less_than", 6, True),
        ("declaration.office", "equals", "nbo", True),
        ("declaration.office", "not_equals", "MBA", True),
        ("declaration.flow", "in", ["export", "transit"], False),
        ("declaration.flow", "not_in", ["export", "transit"], True),
        ("importer.name", "contains", "TRADING", True),
        ("hs.chapter", "equals", "64", True),
        ("hs.code", "starts_with", "6403", True),
        ("origin.country", "equals", "VN", True),
        ("lines.hs_chapters", "contains", "64", True),
        ("lines.hs_chapters", "contains", "6", False),
        ("lines.hs_codes", "starts_with", "6403", True),
        ("lines.origin_countries", "in", ["CN", "VN"], True),
        ("lines.origin_countries", "not_in", ["CN", "VN"], False),
        ("lines.origin_countries", "not_in", ["CN"], True),
    ],
)
def test_comparison_semantics(field: str, op: str, value: Any, expected: bool) -> None:
    assert fires(comparison(field, op, value)) is expected


def test_comparison_on_missing_value_never_matches() -> None:
    no_cif = {"cif_value": None}
    assert not fires(comparison("derived.cif_to_fob_ratio", "greater_than", 0), **no_cif)
    assert not fires(comparison("derived.cif_to_fob_ratio", "not_equals", 5), **no_cif)


def test_unknown_feature_or_incompatible_operator_never_matches() -> None:
    assert not fires(comparison("nope.field", "equals", "x"))
    assert not fires(comparison("declaration.office", "greater_than", 3))
    assert not fires(comparison("declaration.customs_value", "equals", "10000"))
    assert not fires(comparison("declaration.office", "equals", 5), office="5")
    assert not fires(comparison("declaration.office", "in", [5]), office="5")


@pytest.mark.parametrize(
    "unknown",
    [
        comparison("derived.cif_to_fob_ratio", "greater_than", 0),
        comparison("nope.field", "equals", "x"),
        comparison("declaration.office", "greater_than", 3),
        {"type": "rule_ref", "rule_id": "R-GONE"},
    ],
)
def test_negating_something_unknown_does_not_fire(unknown: dict[str, Any]) -> None:
    assert not fires({"type": "not", "child": unknown}, cif_value=None)


def test_unknown_propagates_through_groups_without_hiding_a_definite_answer() -> None:
    unknown = comparison("derived.cif_to_fob_ratio", "greater_than", 0)
    true = comparison("hs.chapter", "equals", "64")
    false = comparison("hs.chapter", "equals", "99")
    no_cif = {"cif_value": None}
    assert fires({"type": "any_of", "children": [unknown, true]}, **no_cif)
    assert not fires({"type": "any_of", "children": [unknown, false]}, **no_cif)
    assert not fires({"type": "all_of", "children": [unknown, true]}, **no_cif)
    not_all = {"type": "not", "child": {"type": "all_of", "children": [unknown, false]}}
    assert fires(not_all, **no_cif)


def test_set_exclusion_on_a_line_list_with_no_data_does_not_fire() -> None:
    lines = [line(1, origin_country=None)]
    excluded = comparison("lines.origin_countries", "not_in", ["CN"])
    assert not fires(excluded, line_items=lines, origin_country=None)


def test_cycle_never_fires_whatever_the_evaluation_order() -> None:
    negated = rule("R-A", {"type": "rule_ref", "rule_id": "R-B", "negated": True})
    back = rule("R-B", {"type": "rule_ref", "rule_id": "R-A"})
    escape = rule(
        "R-C",
        {
            "type": "any_of",
            "children": [
                {"type": "rule_ref", "rule_id": "R-D"},
                comparison("hs.chapter", "equals", "64"),
            ],
        },
    )
    loops_back = rule("R-D", {"type": "rule_ref", "rule_id": "R-C"})
    outside = rule("R-E", {"type": "not", "child": {"type": "rule_ref", "rule_id": "R-A"}})
    rules = [negated, back, escape, loops_back, outside]
    assert evaluate_rules(rules, declaration()) == []
    assert evaluate_rules(list(reversed(rules)), declaration()) == []


def test_dominant_line_drives_declaration_level_hs_features() -> None:
    lines = [
        line(1, hs_code="61091000", customs_value="100", origin_country="BD"),
        line(2, hs_code="87032390", customs_value="90000", origin_country="JP"),
    ]
    assert fires(comparison("hs.chapter", "equals", "87"), line_items=lines)
    assert fires(comparison("origin.country", "equals", "JP"), line_items=lines)
    assert fires(comparison("aggregated.distinct_hs_chapters", "equals", 2), line_items=lines)
    assert fires(comparison("aggregated.max_line_value", "equals", 90000), line_items=lines)


def test_boolean_composition_and_triggers_only_from_matching_branches() -> None:
    expression = {
        "type": "any_of",
        "children": [
            {
                "type": "all_of",
                "children": [
                    comparison("declaration.office", "equals", "NBO"),
                    comparison("declaration.customs_value", "greater_than", 1_000_000),
                ],
            },
            {
                "type": "all_of",
                "children": [
                    comparison("hs.chapter", "equals", "64"),
                    {"type": "not", "child": comparison("origin.country", "equals", "CN")},
                ],
            },
        ],
    }
    hits = evaluate_rules([rule("R-1", expression)], declaration())
    assert [trigger.field for trigger in hits[0].triggers] == ["hs.chapter"]
    assert hits[0].triggers[0].actual == "64"


def test_rule_reference_and_negation() -> None:
    base = rule("R-BASE", comparison("hs.chapter", "equals", "64"))
    uses = rule("R-USES", {"type": "rule_ref", "rule_id": "R-BASE"})
    negated = rule("R-NEG", {"type": "rule_ref", "rule_id": "R-BASE", "negated": True})
    hits = evaluate_rules([uses, negated, base], declaration())
    assert [hit.rule_id for hit in hits] == ["R-USES", "R-BASE"]


def test_reference_to_missing_rule_or_cycle_does_not_fire() -> None:
    missing = rule("R-A", {"type": "rule_ref", "rule_id": "R-GONE", "negated": True})
    loop_a = rule("R-X", {"type": "rule_ref", "rule_id": "R-Y"})
    loop_b = rule("R-Y", {"type": "rule_ref", "rule_id": "R-X"})
    assert evaluate_rules([missing, loop_a, loop_b], declaration()) == []


def test_parse_rejects_empty_groups_and_unknown_keys() -> None:
    with pytest.raises(ValidationError):
        parse_expression({"type": "all_of", "children": []})
    with pytest.raises(ValidationError):
        parse_expression({"type": "comparison", "field": "a", "op": "equals", "value": 1, "x": 1})


@pytest.mark.parametrize(
    ("expression", "fragment"),
    [
        (comparison("nope.field", "equals", "x"), "Unknown feature"),
        (comparison("declaration.office", "greater_than", 3), "cannot be used"),
        (comparison("declaration.customs_value", "equals", "abc"), "number"),
        (comparison("declaration.office", "equals", 5), "text"),
        (comparison("declaration.office", "in", "NBO"), "non-empty list"),
        (comparison("declaration.office", "equals", ["NBO"]), "single value"),
        (comparison("declaration.line_count", "in", ["a"]), "numbers"),
        (comparison("declaration.office", "in", [5]), "text"),
        ({"type": "rule_ref", "rule_id": "R-GONE"}, "does not exist"),
    ],
)
def test_validation_reports_issues(expression: dict[str, Any], fragment: str) -> None:
    issues = validate_expression(parse_expression(expression), known_rule_ids={"R-1"})
    assert len(issues) == 1
    assert fragment in issues[0].message


def test_validation_accepts_a_sound_expression_and_limits_depth() -> None:
    sound = parse_expression(comparison("hs.chapter", "in", ["64", "87"]))
    assert validate_expression(sound) == []
    nested: dict[str, Any] = comparison("hs.chapter", "equals", "64")
    for _ in range(13):
        nested = {"type": "not", "child": nested}
    assert any("deeper" in issue.message for issue in validate_expression(parse_expression(nested)))


def test_referenced_rule_ids() -> None:
    expression = parse_expression(
        {
            "type": "all_of",
            "children": [
                {"type": "rule_ref", "rule_id": "R-1"},
                {"type": "not", "child": {"type": "rule_ref", "rule_id": "R-2"}},
            ],
        }
    )
    assert referenced_rule_ids(expression) == {"R-1", "R-2"}
