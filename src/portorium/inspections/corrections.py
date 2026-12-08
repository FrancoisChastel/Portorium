"""Corrections to the declaration, and the finding types they propose.

An officer corrects a field of the declaration or of one of its lines, adds a line found but not
declared, or removes a line declared but not found. The finding taxonomy's correction mappings
say which finding types such a correction proposes (``docs/outcomes.md``):
``candidates_for_correction`` ranks them and says what each would be pre-filled with.

Pure: values in, values out.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal

from pydantic import TypeAdapter, ValidationError

from portorium.declarations.models import (
    CountryCode,
    Declaration,
    Description,
    HsCode,
    Identifier,
    LineItem,
    Party,
    Unit,
)
from portorium.declarations.models import ShortText as PartyName
from portorium.errors import InvalidRequest
from portorium.inspections.state import Candidate
from portorium.inspections.values import canonical_decimal, field_value
from portorium.outcomes.taxonomy import (
    NUMERIC_PATHS,
    WHOLE_LINE_PATHS,
    CorrectionMapping,
    FindingType,
    TaxonomyDocument,
)

Direction = Literal["increase", "decrease"]
LINE_NUMBER, DECLARED, FOUND = "$line_no", "$declared", "$found"
_EXACT, _ANY = 0, 1
"""A mapping on the direction of the change ranks before one on any change."""

_FOUND: dict[str, TypeAdapter[Any]] = {
    "line.hs_code": TypeAdapter(HsCode),
    "line.origin_country": TypeAdapter(CountryCode),
    "declaration.origin_country": TypeAdapter(CountryCode),
    "line.unit": TypeAdapter(Unit),
    "line.description": TypeAdapter(Description),
    "declaration.regime_code": TypeAdapter(Identifier),
    "declaration.importer": TypeAdapter(PartyName),
    "declaration.exporter": TypeAdapter(PartyName),
    "declaration.declarant": TypeAdapter(PartyName),
}
"""A value found must be one the declaration could hold in that place."""


@dataclass(frozen=True, slots=True)
class Change:
    """A correction as the officer states it: where, and what was found."""

    path: str
    line_no: int | None = None
    found: str | None = None


def _invalid(message: str) -> InvalidRequest:
    return InvalidRequest(message, details=[{"path": "event", "message": message}])


def _plain(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return canonical_decimal(value, at_least_zero=False)
    if isinstance(value, Party):
        return value.name
    return str(value)


def _line(snapshot: Declaration, line_no: int | None) -> LineItem | None:
    return next((line for line in snapshot.line_items if line.line_no == line_no), None)


def declared_value(snapshot: Declaration, change: Change) -> str | None:
    """What the declaration says at the corrected place. Raises ``InvalidRequest`` when the place
    does not exist: a line that is not declared, or a line number on a declaration field."""
    scope, _, name = change.path.partition(".")
    if scope == "declaration":
        if change.line_no is not None:
            raise _invalid(f"{change.path} is a field of the declaration, not of a line.")
        return _plain(getattr(snapshot, name))
    line = _line(snapshot, change.line_no)
    if change.path == "line.added":
        if change.line_no is None or line is not None:
            raise _invalid("An added line needs a line number the declaration does not use.")
        return None
    if line is None:
        raise _invalid(f"The declaration has no line {change.line_no}.")
    return None if change.path == "line.removed" else _plain(getattr(line, name))


def found_value(change: Change) -> str | None:
    """The value found, in the form the declaration holds it. Raises ``InvalidRequest``."""
    if change.path in WHOLE_LINE_PATHS:
        if change.found is not None:
            raise _invalid(f"{change.path} takes no value found.")
        return None
    if change.found is None:
        raise _invalid(f"A correction of {change.path} needs the value found.")
    try:
        if change.path in NUMERIC_PATHS:
            return canonical_decimal(change.found, at_least_zero=True)
        return _plain(_FOUND[change.path].validate_python(change.found))
    except (ValidationError, ValueError):
        raise _invalid(f"The value found does not fit {change.path}.") from None


def direction(path: str, declared: str | None, found: str | None) -> Direction | None:
    """Whether a numeric value went up or down; ``None`` when it was not declared or is not a
    number. Raises ``InvalidRequest`` when nothing changed."""
    if path not in WHOLE_LINE_PATHS and declared == found:
        raise _invalid("The value found is the value declared: there is nothing to correct.")
    if path not in NUMERIC_PATHS or declared is None or found is None:
        return None
    if Decimal(found) == Decimal(declared):
        raise _invalid("The value found is the value declared: there is nothing to correct.")
    return "increase" if Decimal(found) > Decimal(declared) else "decrease"


def _tier(mapping: CorrectionMapping, path: str, moved: Direction | None) -> int | None:
    if mapping.field != path:
        return None
    if mapping.direction == "any":
        return _ANY
    return _EXACT if mapping.direction == moved else None


def _prefill(
    kind: FindingType, mapping: CorrectionMapping, sources: dict[str, Any]
) -> tuple[int | None, dict[str, str]]:
    """The line and field values a mapping fills in. A value that does not fit its field is
    left for the officer rather than refused."""
    fields = {field.name: field for field in kind.fields}
    line_no, values = None, {}
    for name, source in mapping.prefill.items():
        value = sources.get(source)
        if value is None:
            continue
        if source == LINE_NUMBER:
            line_no = value
            continue
        try:
            values[name] = field_value(fields[name], value)
        except ValueError:
            continue
    return line_no, values


def _matches(
    taxonomy: TaxonomyDocument, path: str, moved: Direction | None
) -> Iterator[tuple[int, int, FindingType, CorrectionMapping]]:
    for order, kind in enumerate(taxonomy.types):
        tiers = [
            (tier, mapping)
            for mapping in kind.correctable_from
            if (tier := _tier(mapping, path, moved)) is not None
        ]
        if tiers:
            tier, mapping = min(tiers, key=lambda pair: pair[0])
            yield tier, order, kind, mapping


def candidates_for_correction(
    snapshot: Declaration, change: Change, taxonomy: TaxonomyDocument
) -> list[Candidate]:
    """The finding types whose correction mappings match the corrected path and the direction
    of the change, best first: a mapping on the direction before one on any change, then in the
    taxonomy's order. Each comes with the line and values the correction fills in.

    Raises ``InvalidRequest`` when the correction is not one the declaration allows."""
    declared, found = declared_value(snapshot, change), found_value(change)
    moved = direction(change.path, declared, found)
    sources = {DECLARED: declared, FOUND: found, LINE_NUMBER: change.line_no}
    matches = sorted(_matches(taxonomy, change.path, moved), key=lambda match: match[:2])
    candidates = []
    for rank, (_, _, kind, mapping) in enumerate(matches, start=1):
        line_no, prefill = _prefill(kind, mapping, sources)
        candidates.append(Candidate(type=kind.code, rank=rank, line_no=line_no, prefill=prefill))
    return candidates
