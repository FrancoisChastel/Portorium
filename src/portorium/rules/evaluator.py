"""Evaluate and validate rule expressions.

Evaluation is pure and uses three-valued logic. A comparison on a missing value,
an unknown feature or an incompatible type is *unknown* rather than false, and
unknown propagates through ``not``, ``all_of`` and ``any_of``. A rule fires only
when its expression is definitely true, so it never fires because data was
absent, not even through a negation.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from portorium.declarations.models import Declaration
from portorium.rules.expression import (
    MAX_DEPTH,
    MAX_NODES,
    AllOf,
    AnyOf,
    Comparison,
    ComparisonOp,
    ComparisonValue,
    Expression,
    Not,
    RuleRef,
    referenced_rule_ids,
    walk,
)
from portorium.rules.features import FeatureType, FeatureValue, get_feature
from portorium.rules.models import EffectiveRule, RuleHit, Trigger

_ORDERING_OPS = frozenset(
    {
        ComparisonOp.LESS_THAN,
        ComparisonOp.LESS_THAN_OR_EQUALS,
        ComparisonOp.GREATER_THAN,
        ComparisonOp.GREATER_THAN_OR_EQUALS,
    }
)
_EQUALITY_OPS = frozenset({ComparisonOp.EQUALS, ComparisonOp.NOT_EQUALS})
_SET_OPS = frozenset({ComparisonOp.IN, ComparisonOp.NOT_IN})
_TEXT_OPS = frozenset({ComparisonOp.CONTAINS, ComparisonOp.STARTS_WITH})

ALLOWED_OPS: dict[FeatureType, frozenset[ComparisonOp]] = {
    FeatureType.NUMBER: _ORDERING_OPS | _EQUALITY_OPS | _SET_OPS,
    FeatureType.STRING: _EQUALITY_OPS | _SET_OPS | _TEXT_OPS,
    FeatureType.STRING_LIST: _SET_OPS | _TEXT_OPS,
}

_Verdict = bool | None
"""``None`` means unknown: the data is missing or the condition cannot be evaluated."""
_Result = tuple[_Verdict, list[Trigger]]
_FALSE: _Result = (False, [])
_UNKNOWN: _Result = (None, [])


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _fold(value: object) -> str:
    return str(value).casefold()


def _value_issue(feature_type: FeatureType, op: ComparisonOp, value: ComparisonValue) -> str | None:
    """Why ``value`` cannot be compared with a feature of this type, if it cannot."""
    numeric = feature_type is FeatureType.NUMBER
    if op in _SET_OPS:
        if not isinstance(value, list) or not value:
            return f"'{op.value}' needs a non-empty list of values."
        if numeric and not all(_is_number(item) for item in value):
            return "A numeric feature can only be compared with numbers."
        if not numeric and not all(isinstance(item, str) for item in value):
            return "A text feature can only be compared with text."
        return None
    if isinstance(value, list):
        return f"'{op.value}' needs a single value, not a list."
    if numeric and not _is_number(value):
        return "A numeric feature can only be compared with a number."
    if not numeric and not isinstance(value, str):
        return "A text feature can only be compared with text."
    return None


def _compare_number(actual: float, op: ComparisonOp, expected: ComparisonValue) -> bool:
    if isinstance(expected, list):
        return (actual in {float(item) for item in expected}) == (op is ComparisonOp.IN)
    target = float(expected)
    match op:
        case ComparisonOp.EQUALS:
            return actual == target
        case ComparisonOp.NOT_EQUALS:
            return actual != target
        case ComparisonOp.LESS_THAN:
            return actual < target
        case ComparisonOp.LESS_THAN_OR_EQUALS:
            return actual <= target
        case ComparisonOp.GREATER_THAN:
            return actual > target
        case _:
            return actual >= target


def _matches_text(actual: str, op: ComparisonOp, expected: ComparisonValue) -> bool:
    """Case-insensitive match of one string against the expected value."""
    if isinstance(expected, list):
        return _fold(actual) in {_fold(item) for item in expected}
    folded, target = _fold(actual), _fold(expected)
    if op is ComparisonOp.CONTAINS:
        return target in folded
    if op is ComparisonOp.STARTS_WITH:
        return folded.startswith(target)
    return folded == target


def _compare_string(actual: str, op: ComparisonOp, expected: ComparisonValue) -> bool:
    matched = _matches_text(actual, op, expected)
    return not matched if op in {ComparisonOp.NOT_EQUALS, ComparisonOp.NOT_IN} else matched


def _compare_list(actual: list[str], op: ComparisonOp, expected: ComparisonValue) -> bool:
    """List features match when *any* element matches; ``not_in`` when none does.

    ``contains`` on a list is exact membership of one element.
    """
    if op is ComparisonOp.CONTAINS:
        return _fold(expected) in {_fold(item) for item in actual}
    any_match = any(_matches_text(item, op, expected) for item in actual)
    return not any_match if op is ComparisonOp.NOT_IN else any_match


def compare(
    feature_type: FeatureType, actual: FeatureValue, op: ComparisonOp, expected: ComparisonValue
) -> bool | None:
    """True or False when the comparison can be evaluated, ``None`` when it cannot.

    It cannot when the value is missing (``None`` or an empty list), the operator does not apply
    to the feature's type, or the expected value has the wrong type.
    """
    if actual is None or actual == [] or op not in ALLOWED_OPS[feature_type]:
        return None
    if _value_issue(feature_type, op, expected) is not None:
        return None
    if feature_type is FeatureType.NUMBER and isinstance(actual, float):
        return _compare_number(actual, op, expected)
    if feature_type is FeatureType.STRING and isinstance(actual, str):
        return _compare_string(actual, op, expected)
    if feature_type is FeatureType.STRING_LIST and isinstance(actual, list):
        return _compare_list(actual, op, expected)
    return None


def _all_of(results: Sequence[_Result]) -> _Result:
    verdicts = [verdict for verdict, _ in results]
    if False in verdicts:
        return _FALSE
    if None in verdicts:
        return _UNKNOWN
    return True, [trigger for _, triggers in results for trigger in triggers]


def _any_of(results: Sequence[_Result]) -> _Result:
    matched = [triggers for verdict, triggers in results if verdict is True]
    if matched:
        return True, [trigger for triggers in matched for trigger in triggers]
    return _UNKNOWN if any(verdict is None for verdict, _ in results) else _FALSE


def _rules_on_a_cycle(rules: Mapping[str, EffectiveRule]) -> frozenset[str]:
    """Rules that reference themselves, directly or through other rules."""
    edges = {
        rule_id: targets
        for rule_id, rule in rules.items()
        if (targets := referenced_rule_ids(rule.expression) & rules.keys())
    }

    def reaches_itself(start: str) -> bool:
        pending, seen = list(edges[start]), set[str]()
        while pending:
            current = pending.pop()
            if current == start:
                return True
            if current not in seen:
                seen.add(current)
                pending.extend(edges.get(current, ()))
        return False

    return frozenset(rule_id for rule_id in edges if reaches_itself(rule_id))


class _Evaluation:
    """Evaluates a rule set against one declaration, memoising shared work."""

    def __init__(self, rules: Sequence[EffectiveRule], declaration: Declaration) -> None:
        self._rules = {rule.rule_id: rule for rule in rules}
        self._declaration = declaration
        self._results: dict[str, _Result] = {}
        self._cyclic = _rules_on_a_cycle(self._rules)

    def rule(self, rule_id: str) -> _Result:
        """Unknown for a rule that is not in effect or that takes part in a reference cycle."""
        rule = self._rules.get(rule_id)
        if rule is None or rule_id in self._cyclic:
            return _UNKNOWN
        if rule_id not in self._results:
            self._results[rule_id] = self.node(rule.expression)
        return self._results[rule_id]

    def node(self, node: Expression) -> _Result:
        if isinstance(node, Comparison):
            return self._comparison(node)
        if isinstance(node, AllOf):
            return _all_of([self.node(child) for child in node.children])
        if isinstance(node, AnyOf):
            return _any_of([self.node(child) for child in node.children])
        if isinstance(node, Not):
            verdict = self.node(node.child)[0]
            return (None if verdict is None else not verdict), []
        return self._rule_ref(node)

    def _comparison(self, node: Comparison) -> _Result:
        feature = get_feature(node.field)
        if feature is None:
            return _UNKNOWN
        actual = feature.compute(self._declaration)
        verdict = compare(feature.type, actual, node.op, node.value)
        if verdict is None or actual is None:
            return _UNKNOWN
        if not verdict:
            return _FALSE
        trigger = Trigger(field=node.field, op=node.op.value, expected=node.value, actual=actual)
        return True, [trigger]

    def _rule_ref(self, node: RuleRef) -> _Result:
        fired = self.rule(node.rule_id)[0]
        if fired is None:
            return _UNKNOWN
        if fired == node.negated:
            return _FALSE
        trigger = Trigger(
            field=f"rule:{node.rule_id}",
            op="not_fired" if node.negated else "fired",
            expected=True,
            actual=str(fired).lower(),
        )
        return True, [trigger]


def evaluate_rules(rules: Sequence[EffectiveRule], declaration: Declaration) -> list[RuleHit]:
    """Return one hit per rule that fires, in the order the rules were given."""
    evaluation = _Evaluation(rules, declaration)
    hits: list[RuleHit] = []
    for rule in rules:
        result = evaluation.rule(rule.rule_id)
        if result[0] is not True:
            continue
        hits.append(
            RuleHit(
                rule_id=rule.rule_id,
                version=rule.version,
                title=rule.title,
                channel=rule.channel,
                control_type=rule.control_type,
                mandatory=rule.mandatory,
                triggers=result[1],
            )
        )
    return hits


@dataclass(frozen=True, slots=True)
class ExpressionIssue:
    path: str
    message: str


def _comparison_issue(node: Comparison) -> str | None:
    feature = get_feature(node.field)
    if feature is None:
        return f"Unknown feature '{node.field}'."
    if node.op not in ALLOWED_OPS[feature.type]:
        return f"Operator '{node.op.value}' cannot be used on a {feature.type.value} feature."
    return _value_issue(feature.type, node.op, node.value)


def validate_expression(
    expression: Expression, known_rule_ids: Collection[str] | None = None
) -> list[ExpressionIssue]:
    """Report everything that would stop the expression from evaluating as intended.

    Pass ``known_rule_ids`` to also check that every ``rule_ref`` has a target.
    """
    issues: list[ExpressionIssue] = []
    count = 0
    for index, (node, depth) in enumerate(walk(expression)):
        count += 1
        path = f"node[{index}]"
        if depth > MAX_DEPTH:
            issues.append(ExpressionIssue(path, f"Nesting is deeper than {MAX_DEPTH} levels."))
            break
        if isinstance(node, Comparison):
            if (message := _comparison_issue(node)) is not None:
                issues.append(ExpressionIssue(path, message))
        elif (
            isinstance(node, RuleRef)
            and known_rule_ids is not None
            and node.rule_id not in known_rule_ids
        ):
            issues.append(
                ExpressionIssue(path, f"Referenced rule '{node.rule_id}' does not exist.")
            )
    if count > MAX_NODES:
        issues.append(ExpressionIssue("node[0]", f"Expression has more than {MAX_NODES} nodes."))
    return issues
