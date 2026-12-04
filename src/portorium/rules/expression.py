"""The rule expression language.

A rule's condition is a tree: comparisons on catalogue features, combined with
``all_of`` / ``any_of`` / ``not``, plus ``rule_ref`` to reuse another rule.
The tree is plain data (JSON), so it can be stored, diffed, versioned and
reviewed. See ``docs/rule-language.md``.
"""

from __future__ import annotations

from collections.abc import Iterator
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    TypeAdapter,
)

MAX_DEPTH = 12
MAX_NODES = 200


class ComparisonOp(StrEnum):
    EQUALS = "equals"
    NOT_EQUALS = "not_equals"
    LESS_THAN = "less_than"
    LESS_THAN_OR_EQUALS = "less_than_or_equals"
    GREATER_THAN = "greater_than"
    GREATER_THAN_OR_EQUALS = "greater_than_or_equals"
    IN = "in"
    NOT_IN = "not_in"
    CONTAINS = "contains"
    STARTS_WITH = "starts_with"


Scalar = StrictBool | StrictInt | StrictFloat | StrictStr
ComparisonValue = Scalar | list[StrictInt | StrictFloat | StrictStr]


class _Node(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Comparison(_Node):
    type: Literal["comparison"] = "comparison"
    field: str = Field(min_length=1, max_length=128)
    op: ComparisonOp
    value: ComparisonValue


class AllOf(_Node):
    type: Literal["all_of"] = "all_of"
    children: list[Expression] = Field(min_length=1)
    label: str | None = Field(default=None, max_length=120)


class AnyOf(_Node):
    type: Literal["any_of"] = "any_of"
    children: list[Expression] = Field(min_length=1)
    label: str | None = Field(default=None, max_length=120)


class Not(_Node):
    type: Literal["not"] = "not"
    child: Expression


class RuleRef(_Node):
    """Fires when the referenced rule fires (or does not, when ``negated``)."""

    type: Literal["rule_ref"] = "rule_ref"
    rule_id: str = Field(min_length=1, max_length=64)
    negated: bool = False


Expression = Annotated[
    Comparison | AllOf | AnyOf | Not | RuleRef,
    Field(discriminator="type"),
]

AllOf.model_rebuild()
AnyOf.model_rebuild()
Not.model_rebuild()

_ADAPTER: TypeAdapter[Expression] = TypeAdapter(Expression)


def parse_expression(data: object) -> Expression:
    """Parse untrusted JSON-like data into an expression tree."""
    return _ADAPTER.validate_python(data)


def dump_expression(expression: Expression) -> dict[str, object]:
    dumped: dict[str, object] = _ADAPTER.dump_python(expression, mode="json")
    return dumped


def walk(expression: Expression, depth: int = 1) -> Iterator[tuple[Expression, int]]:
    """Yield every node with its depth (root is 1)."""
    yield expression, depth
    if isinstance(expression, AllOf | AnyOf):
        for child in expression.children:
            yield from walk(child, depth + 1)
    elif isinstance(expression, Not):
        yield from walk(expression.child, depth + 1)


def referenced_rule_ids(expression: Expression) -> set[str]:
    return {node.rule_id for node, _ in walk(expression) if isinstance(node, RuleRef)}
