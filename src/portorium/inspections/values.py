"""The values an inspection records: what officers write, and the values of finding fields.

Officer text ends up in a signed report, so it follows the rules of the taxonomy's texts: no
control or bidirectional characters, no line or paragraph separators, and something visible.
A finding's field values are checked against the kind of the field in the finding taxonomy and
stored in one canonical form: numbers and amounts as decimal strings, dates as ``YYYY-MM-DD``.

Pure: values in, values out.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Annotated

from pydantic import (
    StrictFloat,
    StrictInt,
    StrictStr,
    StringConstraints,
    TypeAdapter,
    ValidationError,
)

from portorium.localized import Paragraph, SingleLine, bounded
from portorium.outcomes.taxonomy import FindingField

Note = Annotated[str, bounded(2000), Paragraph]
"""A note, an observation or a reason, as the officer wrote it."""
Observations = Annotated[str, bounded(10_000), Paragraph]
SuggestionText = Annotated[str, bounded(1000), Paragraph]
"""What an officer writes for the text-to-finding plugin: one sentence or a few."""
Locale = Annotated[
    str, StringConstraints(pattern=r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{1,8})*$", max_length=35)
]
"""A BCP 47 tag, as the officer's client gives it: ``fr``, ``en``, ``fr-CH``."""
ShortText = Annotated[str, bounded(256), SingleLine]
Reference = Annotated[str, bounded(64), SingleLine]
"""A seal number or a sample reference."""
MIN_JUSTIFICATION = 10
Justification = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=MIN_JUSTIFICATION, max_length=2000),
    Paragraph,
]
"""A written justification: at least ten characters once surrounding white space is removed."""
Code = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,40}$")]
"""A code a report records whatever the language: a checklist item, a scope, a category."""
FieldInput = StrictStr | StrictInt | StrictFloat
"""A value as a client or a plugin sends it, before it is checked against its field. Strict, so
that ``true`` is not read as ``1``."""

MAX_DIGITS = 20
MAX_DECIMALS = 4
_TEXTS = {
    "string": TypeAdapter(ShortText),
    "text": TypeAdapter(Annotated[str, bounded(2000), Paragraph]),
}
_PARAGRAPH = TypeAdapter(Note)


def canonical_decimal(value: FieldInput | Decimal, *, at_least_zero: bool) -> str:
    """``value`` as a decimal string in one form: no exponent, no trailing zero, ``0`` for zero.

    Bounded before anything is computed from it, so that an exponent such as ``1E+999999999``
    costs nothing and is refused: at most ``MAX_DIGITS`` digits, of which at most
    ``MAX_DECIMALS`` after the point. An amount is not negative, not even ``-0``.
    """
    if isinstance(value, bool):
        raise ValueError("must be a number")
    try:
        number = value if isinstance(value, Decimal) else Decimal(str(value).strip())
    except InvalidOperation:
        raise ValueError("must be a number") from None
    if not number.is_finite():
        raise ValueError("must be a finite number")
    if at_least_zero and number.is_signed():
        raise ValueError("must not be negative")
    if number.is_zero():
        return "0"
    bounds = f"must have at most {MAX_DIGITS} digits and {MAX_DECIMALS} decimals"
    if not -MAX_DECIMALS <= number.adjusted() < MAX_DIGITS:
        raise ValueError(bounds)
    normal = number.normalize()
    exponent = normal.as_tuple().exponent
    if len(normal.as_tuple().digits) > MAX_DIGITS or (
        isinstance(exponent, int) and exponent < -MAX_DECIMALS
    ):
        raise ValueError(bounds)
    return format(normal, "f")


def _date(value: FieldInput) -> str:
    if not isinstance(value, str):
        raise ValueError("must be a date written YYYY-MM-DD")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ValueError("must be a date written YYYY-MM-DD") from None
    if parsed.isoformat() != value:
        raise ValueError("must be a date written YYYY-MM-DD")
    return value


def _text(kind: str, value: FieldInput) -> str:
    if not isinstance(value, str):
        raise ValueError("must be a text")
    try:
        text: str = _TEXTS[kind].validate_python(value)
    except ValidationError:
        raise ValueError("must be a visible text without control characters") from None
    return text


def field_value(field: FindingField, value: FieldInput) -> str:
    """``value`` in its canonical form for ``field``; ``ValueError`` says why it does not fit.

    A ``line`` field is not given here: a finding holds its line on its own.
    """
    if field.type in _TEXTS:
        return _text(field.type, value)
    if field.type in ("number", "amount"):
        return canonical_decimal(value, at_least_zero=field.type == "amount")
    if field.type == "date":
        return _date(value)
    if field.type == "enum":
        if value not in {option.value for option in field.options}:
            raise ValueError("must be one of the field's options")
        return str(value)
    raise ValueError("cannot be given a value here")


def paragraph_or_none(value: str) -> str | None:
    """``value`` if it is acceptable officer text, else ``None``: for texts the core receives
    from a plugin and must not show as they came."""
    try:
        text: str = _PARAGRAPH.validate_python(value)
    except ValidationError:
        return None
    return text
