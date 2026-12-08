"""Canonical declaration model.

This is the single shape the core reasons about. Connectors translate a
declaration system's native format (ASYCUDA World, national systems) into it;
nothing country-specific belongs here. Monetary amounts are expressed in one
currency per declaration (``currency``), normally the national currency used
for customs value.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Annotated

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

CountryCode = Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")]
CurrencyCode = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
HsCode = Annotated[str, StringConstraints(pattern=r"^[0-9]{6,12}$")]
Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._/:-]{0,63}$")]
"""Plain ASCII, no whitespace and no invisible characters.

An identifier keys idempotency and the random draw, so two spellings that
look the same must not be two different identifiers.
"""
ShortText = Annotated[str, StringConstraints(min_length=1, max_length=256)]
Amount = Annotated[Decimal, Field(ge=0, max_digits=20, decimal_places=4)]

MAX_LINE_ITEMS = 999
MAX_VERSION = 2**31 - 1


class Flow(StrEnum):
    IMPORT = "import"
    EXPORT = "export"
    TRANSIT = "transit"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Party(_Frozen):
    """A trader or intermediary named on the declaration."""

    name: ShortText
    id: Identifier | None = None
    registered_on: date | None = None


class LineItem(_Frozen):
    line_no: int = Field(ge=1, le=MAX_LINE_ITEMS)
    hs_code: HsCode
    description: Annotated[str, StringConstraints(min_length=1, max_length=2000)]
    customs_value: Amount
    gross_weight_kg: Amount
    origin_country: CountryCode | None = None
    quantity: Amount | None = None
    unit: Annotated[str, StringConstraints(min_length=1, max_length=16)] | None = None


class Declaration(_Frozen):
    """One version of a customs declaration, as lodged.

    ``declaration_id`` is the identifier assigned by the declaration system;
    ``version`` increases with each amendment. Together they identify exactly
    what a decision was taken on.
    """

    declaration_id: Identifier
    version: int = Field(default=1, ge=1, le=MAX_VERSION)
    office: Identifier
    flow: Flow
    regime_code: Identifier | None = None
    registered_at: AwareDatetime
    importer: Party
    declarant: Party | None = None
    exporter: Party | None = None
    origin_country: CountryCode | None = None
    currency: CurrencyCode
    fob_value: Amount | None = None
    cif_value: Amount | None = None
    container_ids: list[Identifier] = Field(default_factory=list, max_length=500)
    line_items: list[LineItem] = Field(min_length=1, max_length=MAX_LINE_ITEMS)

    @model_validator(mode="after")
    def _line_numbers_are_unique(self) -> Declaration:
        numbers = [line.line_no for line in self.line_items]
        if len(numbers) != len(set(numbers)):
            raise ValueError("line_items must have unique line_no values")
        return self

    def dominant_line(self) -> LineItem:
        """The line with the highest customs value; the lowest line number breaks ties."""
        return max(self.line_items, key=lambda line: (line.customs_value, -line.line_no))
