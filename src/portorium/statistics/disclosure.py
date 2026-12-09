"""Which figures of the random-check monitor can be shown without singling out an officer.

A figure describes the inspections of one **cell**: an office or the network, a control type, a
kind (random or targeted) and the reports that carry the measure (a waiting time or a checklist is
not on every report). A cell is shown only if at least ``MIN_OFFICERS`` distinct officers signed
the reports it counts. Counting officers per office is not enough: in an office of six, the one
officer who performs physical checks, or the only one whose reports carry a checklist, would be
the office's figure.

Withholding a cell is not enough either, since the network figure minus the cells shown gives the
cells withheld. So, at the level of offices and again within each control type, kind and measure,
the groups withheld together must also reach ``MIN_OFFICERS``: until they do, the smallest group
shown (fewest officers, then fewest inspections, then by name) is withheld too. The network figure
of a cell is shown only if the whole cell has ``MIN_OFFICERS`` officers.

Pure: values in, values out.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Protocol

MIN_OFFICERS = 5
NETWORK = None
CellKey = tuple[str | None, str, str, str]
"""``(office, control type, kind, measure)``; the office is ``None`` for the network, and the
measure names which reports a figure counts."""


class Signed(Protocol):
    """What disclosure needs of an inspection."""

    @property
    def office(self) -> str: ...
    @property
    def officer(self) -> str: ...
    @property
    def control_type(self) -> str: ...
    @property
    def kind(self) -> str: ...


def _fold(
    groups: Mapping[str, set[str]], counts: Mapping[str, int], shown: Iterable[str]
) -> list[str]:
    """``shown`` less the smallest groups, until those not shown have enough officers together."""
    kept = [group for group in shown if group in groups]
    rest: set[str] = set().union(*(names for group, names in groups.items() if group not in kept))
    while kept and rest and len(rest) < MIN_OFFICERS:
        smallest = min(kept, key=lambda group: (len(groups[group]), counts[group], group))
        kept.remove(smallest)
        rest |= groups[smallest]
    return sorted(kept)


def _officers(inspected: Iterable[Signed]) -> tuple[dict[str, set[str]], dict[str, int]]:
    officers: dict[str, set[str]] = {}
    counts: dict[str, int] = {}
    for item in inspected:
        officers.setdefault(item.office, set()).add(item.officer)
        counts[item.office] = counts.get(item.office, 0) + 1
    return officers, counts


def shown_offices(inspected: Sequence[Signed]) -> list[str]:
    """The offices with enough officers, less those that would give the others away."""
    officers, counts = _officers(inspected)
    enough = [office for office, names in officers.items() if len(names) >= MIN_OFFICERS]
    return _fold(officers, counts, enough)


def _within(counted: Sequence[Signed], offices: Sequence[str], measure: str) -> set[CellKey]:
    shown: set[CellKey] = set()
    for control_type, kind in sorted({(item.control_type, item.kind) for item in counted}):
        within = [
            item for item in counted if (item.control_type, item.kind) == (control_type, kind)
        ]
        officers, counts = _officers(within)
        if len(set().union(*officers.values())) < MIN_OFFICERS:
            continue
        shown.add((NETWORK, control_type, kind, measure))
        enough = [office for office in offices if len(officers.get(office, ())) >= MIN_OFFICERS]
        shown.update(
            (office, control_type, kind, measure) for office in _fold(officers, counts, enough)
        )
    return shown


def shown_cells[T: Signed](
    inspected: Sequence[T], offices: Sequence[str], measures: Mapping[str, Callable[[T], bool]]
) -> frozenset[CellKey]:
    """The cells that can be shown, for the network and for ``offices``: for each measure, those
    of the reports ``measures`` says carry it."""
    shown: set[CellKey] = set()
    for measure, carries in measures.items():
        shown |= _within([item for item in inspected if carries(item)], offices, measure)
    return frozenset(shown)
