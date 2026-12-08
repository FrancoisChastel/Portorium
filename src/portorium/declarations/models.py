"""Canonical declaration model.

This is the single shape the core reasons about. Connectors translate a
declaration system's native format (ASYCUDA World, national systems) into it;
nothing country-specific belongs here. Monetary amounts are expressed in one
currency per declaration (``currency``), normally the national currency used
for customs value.
"""

from __future__ import annotations

import datetime as dt
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Annotated

from pydantic import (
    AfterValidator,
    AnyUrl,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

CountryCode = Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")]
CurrencyCode = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
HsCode = Annotated[str, StringConstraints(pattern=r"^\d{6,12}$")]
Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._/:-]{0,63}$")]
"""Plain ASCII, no whitespace and no invisible characters.

An identifier keys idempotency and the random draw, so two spellings that
look the same must not be two different identifiers.
"""
ShortText = Annotated[str, StringConstraints(min_length=1, max_length=256)]
Amount = Annotated[Decimal, Field(ge=0, max_digits=20, decimal_places=4)]

MAX_LINE_ITEMS = 999
MAX_VERSION = 2**31 - 1
MAX_DOCUMENTS = 200
MAX_REFERENCE_LENGTH = 2048

DocumentNumber = Annotated[
    str, StringConstraints(min_length=1, max_length=64, pattern=r"^[^\x00-\x1f\x7f-\x9f]*$")
]
"""As printed on the document, spaces and any script included, but no control characters."""
Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


def _stable_reference(reference: AnyUrl) -> AnyUrl:
    """A reference is stored for ever and sent to every signal provider, so it must identify the
    file and nothing more: no credentials, and a stored form short enough to be read back.

    The length is that of the normalised form, which is what is stored: percent-encoding can make
    it several times longer than the input.
    """
    if reference.username or reference.password:
        raise ValueError("a reference must not contain a user name or password")
    if len(str(reference)) > MAX_REFERENCE_LENGTH:
        raise ValueError(
            f"a reference must be at most {MAX_REFERENCE_LENGTH} characters once normalised"
        )
    return reference


DocumentReference = Annotated[AnyUrl, AfterValidator(_stable_reference)]
"""Any absolute URI that passes ``_stable_reference``. Which schemes a deployment accepts is
checked where a declaration enters the core (``PORTORIUM_DOCUMENT_REFERENCE_SCHEMES``), not here:
the model has no settings, and a stored snapshot must stay valid whatever the deployment accepts
later."""


class Flow(StrEnum):
    IMPORT = "import"
    EXPORT = "export"
    TRANSIT = "transit"


class DocumentKind(StrEnum):
    """International kinds of document, closed: a national form is ``other``."""

    INVOICE = "invoice"
    PACKING_LIST = "packing_list"
    TRANSPORT_DOCUMENT = "transport_document"
    CERTIFICATE_OF_ORIGIN = "certificate_of_origin"
    LICENCE = "licence"
    OTHER = "other"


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


class DeclarationDocument(_Frozen):
    """A document lodged with the declaration, as the declaration system lists it.

    The core keeps what identifies the document, not the file: ``reference``
    says where the declaration system keeps it, and ``sha256`` lets whoever
    fetches it check that it is the same file.
    """

    kind: DocumentKind
    number: DocumentNumber
    # ``dt.date``: in the class body, a field named ``date`` hides the type.
    date: dt.date | None = None
    issuer: ShortText | None = None
    reference: DocumentReference | None = None
    sha256: Sha256 | None = None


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
    documents: list[DeclarationDocument] = Field(default_factory=list, max_length=MAX_DOCUMENTS)
    """Empty when the declaration system lists none, and in snapshots stored before 0.2."""

    @model_validator(mode="after")
    def _line_numbers_are_unique(self) -> Declaration:
        numbers = [line.line_no for line in self.line_items]
        if len(numbers) != len(set(numbers)):
            raise ValueError("line_items must have unique line_no values")
        return self

    def dominant_line(self) -> LineItem:
        """The line with the highest customs value; the lowest line number breaks ties."""
        return max(self.line_items, key=lambda line: (line.customs_value, -line.line_no))
