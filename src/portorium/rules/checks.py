"""What must hold before a rule version may be published.

Checked when a version is submitted and again when it is approved, because
the rules it refers to and the active policy can change in between.
"""

from __future__ import annotations

from collections.abc import Mapping

from sqlalchemy import select
from sqlalchemy.orm import Session

from portorium.decisions.policy_service import active_document
from portorium.errors import Conflict, InvalidRequest
from portorium.rules.evaluator import validate_expression
from portorium.rules.expression import Expression, parse_expression, referenced_rule_ids
from portorium.rules.orm import RuleVersion
from portorium.rules.schemas import RuleStatus


def ensure_valid_expression(expression: Expression) -> None:
    issues = validate_expression(expression)
    if issues:
        details = [{"path": issue.path, "message": issue.message} for issue in issues]
        raise InvalidRequest("The rule expression is not valid.", details=details)


def _active_references(session: Session) -> dict[str, set[str]]:
    """For each rule with an active version, the rules that version refers to."""
    rows = session.execute(
        select(RuleVersion.rule_id, RuleVersion.expression).where(
            RuleVersion.status == RuleStatus.ACTIVE.value
        )
    )
    return {rule_id: referenced_rule_ids(parse_expression(expr)) for rule_id, expr in rows}


def find_cycle(graph: Mapping[str, set[str]], start: str) -> list[str] | None:
    """A path of rule ids leading from ``start`` back to itself, if there is one."""
    stack: list[tuple[str, list[str]]] = [(start, [start])]
    visited: set[str] = set()
    while stack:
        node, path = stack.pop()
        for target in sorted(graph.get(node, ())):
            if target == start:
                return path
            if target not in visited:
                visited.add(target)
                stack.append((target, [*path, target]))
    return None


def _ensure_references_resolve(session: Session, rule: RuleVersion, refs: set[str]) -> None:
    graph = _active_references(session)
    # A reference to the rule itself is reported as a cycle below, not as a missing rule.
    missing = sorted(ref for ref in refs if ref not in graph and ref != rule.rule_id)
    if missing:
        raise Conflict(
            "Every referenced rule must have an active version.",
            details={"missing_rules": missing},
        )
    cycle = find_cycle({**graph, rule.rule_id: refs}, rule.rule_id)
    if cycle is not None:
        raise Conflict("Rule references must not form a cycle.", details={"cycle": cycle})


def _ensure_policy_vocabulary(session: Session, rule: RuleVersion) -> None:
    policy = active_document(session)
    if policy is None or policy.knows(rule.channel, rule.control_type):
        return
    raise InvalidRequest(
        f"The active policy does not define '{rule.channel}/{rule.control_type}'.",
        details={"channels": list(policy.channels), "control_types": list(policy.control_types)},
    )


def ensure_publishable(session: Session, rule: RuleVersion) -> None:
    expression = parse_expression(rule.expression)
    ensure_valid_expression(expression)
    _ensure_references_resolve(session, rule, referenced_rule_ids(expression))
    _ensure_policy_vocabulary(session, rule)
