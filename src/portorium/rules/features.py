"""Feature catalogue: the only names a rule expression may reference.

Every feature is a pure function of one declaration, so a decision can be
reproduced from the stored declaration snapshot alone. A feature returns
``None`` when the underlying data is absent; comparisons on a missing value
never match (see ``evaluator``).

Declaration-level HS and origin features describe the *dominant* line, i.e.
the line with the highest customs value. Use the ``lines.*`` list features to
match any line.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from portorium.declarations.models import Declaration

FeatureValue = float | str | list[str] | None


class FeatureType(StrEnum):
    NUMBER = "number"
    STRING = "string"
    STRING_LIST = "string_list"


@dataclass(frozen=True, slots=True)
class Feature:
    path: str
    type: FeatureType
    description: str
    compute: Callable[[Declaration], FeatureValue]


def _total_value(d: Declaration) -> float:
    return float(sum(line.customs_value for line in d.line_items))


def _total_weight(d: Declaration) -> float:
    return float(sum(line.gross_weight_kg for line in d.line_items))


def _ratio(numerator: float | None, denominator: float | None) -> float | None:
    if numerator is None or denominator is None or denominator <= 0:
        return None
    return numerator / denominator


def _optional_float(value: Decimal | None) -> float | None:
    return None if value is None else float(value)


def _declarant_id(d: Declaration) -> str | None:
    return d.declarant.id if d.declarant else None


def _declarant_name(d: Declaration) -> str | None:
    return d.declarant.name if d.declarant else None


def _exporter_name(d: Declaration) -> str | None:
    return d.exporter.name if d.exporter else None


def _whole_months(start: date, end: date) -> float | None:
    if end < start:
        return None
    months = (end.year - start.year) * 12 + (end.month - start.month)
    if end.day < start.day:
        months -= 1
    return float(months)


def _importer_age_months(d: Declaration) -> float | None:
    if d.importer.registered_on is None:
        return None
    return _whole_months(d.importer.registered_on, d.registered_at.date())


def _origin_country(d: Declaration) -> str | None:
    return d.origin_country or d.dominant_line().origin_country


def _line_origins(d: Declaration) -> list[str]:
    return sorted({line.origin_country for line in d.line_items if line.origin_country})


def _line_chapters(d: Declaration) -> list[str]:
    return sorted({line.hs_code[:2] for line in d.line_items})


def _min_line_value_per_kg(d: Declaration) -> float | None:
    ratios = [
        ratio
        for line in d.line_items
        if (ratio := _ratio(float(line.customs_value), float(line.gross_weight_kg))) is not None
    ]
    return min(ratios) if ratios else None


_N = FeatureType.NUMBER
_S = FeatureType.STRING
_L = FeatureType.STRING_LIST

_FEATURES: tuple[Feature, ...] = (
    Feature("declaration.office", _S, "Customs office of lodgement.", lambda d: d.office),
    Feature("declaration.flow", _S, "import, export or transit.", lambda d: d.flow.value),
    Feature("declaration.regime_code", _S, "Customs procedure code.", lambda d: d.regime_code),
    Feature("declaration.customs_value", _N, "Sum of line customs values.", _total_value),
    Feature("declaration.gross_weight_kg", _N, "Sum of line gross weights.", _total_weight),
    Feature(
        "declaration.fob_value", _N, "Declared FOB value.", lambda d: _optional_float(d.fob_value)
    ),
    Feature(
        "declaration.cif_value", _N, "Declared CIF value.", lambda d: _optional_float(d.cif_value)
    ),
    Feature("declaration.line_count", _N, "Number of lines.", lambda d: float(len(d.line_items))),
    Feature(
        "declaration.container_count",
        _N,
        "Number of containers.",
        lambda d: float(len(d.container_ids)),
    ),
    Feature("importer.id", _S, "Importer identifier.", lambda d: d.importer.id),
    Feature("importer.name", _S, "Importer name.", lambda d: d.importer.name),
    Feature(
        "importer.age_months",
        _N,
        "Whole months between the importer's registration and the declaration.",
        _importer_age_months,
    ),
    Feature("declarant.id", _S, "Declarant identifier.", _declarant_id),
    Feature("declarant.name", _S, "Declarant name.", _declarant_name),
    Feature("exporter.name", _S, "Exporter name.", _exporter_name),
    Feature(
        "origin.country",
        _S,
        "Declared country of origin, else the dominant line's origin.",
        _origin_country,
    ),
    Feature(
        "hs.chapter",
        _S,
        "HS chapter of the dominant line.",
        lambda d: d.dominant_line().hs_code[:2],
    ),
    Feature(
        "hs.heading",
        _S,
        "HS heading of the dominant line.",
        lambda d: d.dominant_line().hs_code[:4],
    ),
    Feature(
        "hs.subheading",
        _S,
        "HS subheading of the dominant line.",
        lambda d: d.dominant_line().hs_code[:6],
    ),
    Feature(
        "hs.code", _S, "Full tariff code of the dominant line.", lambda d: d.dominant_line().hs_code
    ),
    Feature(
        "lines.hs_codes",
        _L,
        "Tariff codes of all lines.",
        lambda d: sorted({line.hs_code for line in d.line_items}),
    ),
    Feature("lines.hs_chapters", _L, "HS chapters of all lines.", _line_chapters),
    Feature("lines.origin_countries", _L, "Origin countries of all lines.", _line_origins),
    Feature(
        "derived.cif_to_fob_ratio",
        _N,
        "CIF value divided by FOB value.",
        lambda d: _ratio(_optional_float(d.cif_value), _optional_float(d.fob_value)),
    ),
    Feature(
        "derived.value_per_kg",
        _N,
        "Total customs value divided by total gross weight.",
        lambda d: _ratio(_total_value(d), _total_weight(d)),
    ),
    Feature(
        "aggregated.distinct_origins",
        _N,
        "Number of distinct line origin countries.",
        lambda d: float(len(_line_origins(d))),
    ),
    Feature(
        "aggregated.distinct_hs_chapters",
        _N,
        "Number of distinct HS chapters across lines.",
        lambda d: float(len(_line_chapters(d))),
    ),
    Feature(
        "aggregated.max_line_value",
        _N,
        "Highest line customs value.",
        lambda d: float(max(line.customs_value for line in d.line_items)),
    ),
    Feature(
        "aggregated.min_line_value_per_kg",
        _N,
        "Lowest line customs value per kilogram.",
        _min_line_value_per_kg,
    ),
)

CATALOGUE: dict[str, Feature] = {feature.path: feature for feature in _FEATURES}


def get_feature(path: str) -> Feature | None:
    return CATALOGUE.get(path)
