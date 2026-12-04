"""Request and response shapes of the rules API."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from portorium.declarations.models import Flow, Identifier
from portorium.rules.expression import Expression
from portorium.rules.models import Code


class RuleStatus(StrEnum):
    DRAFT = "draft"
    IN_REVIEW = "in_review"
    REJECTED = "rejected"
    ACTIVE = "active"
    PAUSED = "paused"
    SUPERSEDED = "superseded"
    RETIRED = "retired"


OPEN_STATUSES = (RuleStatus.DRAFT, RuleStatus.IN_REVIEW)
"""A rule has at most one version still being written or reviewed."""
LIVE_STATUSES = (RuleStatus.ACTIVE, RuleStatus.PAUSED)
"""A rule has at most one published version that has not been replaced or retired."""

_Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
_Hypothesis = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)
]
_LegalBasis = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)
]
_Tag = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]


class RuleContent(BaseModel):
    """Everything an author writes. A rule is a hypothesis with an expiry date:
    only a mandatory rule (one that applies a legal obligation) may run without one."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    title: _Title
    hypothesis: _Hypothesis
    expression: Expression
    channel: Code
    control_type: Code
    mandatory: bool = False
    valid_from: AwareDatetime
    valid_until: AwareDatetime | None = None
    scope_offices: list[Identifier] = Field(default_factory=list, max_length=200)
    scope_flows: list[Flow] = Field(default_factory=list, max_length=len(Flow))
    legal_basis: _LegalBasis | None = None
    tags: list[_Tag] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def _validity_window(self) -> RuleContent:
        if self.valid_until is None:
            if not self.mandatory:
                raise ValueError("valid_until is required unless the rule is mandatory")
        elif self.valid_until <= self.valid_from:
            raise ValueError("valid_until must be later than valid_from")
        return self


class RuleVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    rule_id: str
    version: int
    title: str
    hypothesis: str
    expression: dict[str, Any]
    channel: str
    control_type: str
    mandatory: bool
    valid_from: datetime
    valid_until: datetime | None
    scope_offices: list[str]
    scope_flows: list[str]
    legal_basis: str | None
    tags: list[str]
    status: RuleStatus
    created_by: str
    created_at: datetime
    submitted_by: str | None
    submitted_at: datetime | None
    reviewed_by: str | None
    reviewed_at: datetime | None
    review_comment: str | None


class FeatureOut(BaseModel):
    path: str
    type: str
    description: str
    operators: list[str]
