"""Request bodies shared by several features."""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Explanation = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
]
MAX_INT32 = 2_147_483_647
PositiveId = Annotated[int, Field(ge=1, le=MAX_INT32)]
"""A path or query integer that is safe to compare with a 32-bit database column."""


class _Body(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Reason(_Body):
    reason: Explanation


class Comment(_Body):
    comment: Explanation


class OptionalComment(_Body):
    comment: Explanation | None = None
