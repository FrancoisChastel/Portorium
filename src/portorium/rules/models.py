"""Value objects shared by the rule evaluator and the decision engine."""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from portorium.rules.expression import ComparisonValue, Expression

Code = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,31}$")]
"""A channel or control-type code, as defined by the active decision policy."""


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class EffectiveRule(_Frozen):
    """A published rule version that applies to the declaration being decided."""

    rule_id: str
    version: int
    title: str
    expression: Expression
    channel: Code
    control_type: Code
    mandatory: bool = False


class Trigger(_Frozen):
    """One condition that matched, with the value that made it match."""

    field: str
    op: str
    expected: ComparisonValue
    actual: float | str | list[str]


class RuleHit(_Frozen):
    rule_id: str
    version: int
    title: str
    channel: Code
    control_type: Code
    mandatory: bool
    triggers: list[Trigger] = Field(default_factory=list)
