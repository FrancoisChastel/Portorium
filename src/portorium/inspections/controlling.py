"""Which decisions of a declaration an inspection follows.

An inspection is of a declaration. It is opened on the declaration's **latest** decided version,
whose snapshot the officer corrects, and follows its **controlling** decision. When a standing held
the latest version (ADR 0015), that is the latest: it carries every control its lower versions were
given, in its own policy's order. Otherwise (versions decided before ADR 0015, which an amendment
could lower) it is the strictest control outcome among its versions so far, the highest channel by
the rank its policy gives it, ties going to the latest version. An amendment can therefore never
lower the control an officer is told to perform.

A declaration waits for an inspection from its first **controlled** version: one whose outcome is a
control (a control type other than its policy's default and other than ``none``), and whose own
outcome, before a standing held it, was one too. A version held at a lower version's control asks
for no new inspection: after a report, an amendment waits again only if its own content or the draw
called for a control.

Pure: values in, values out.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from portorium.decisions.policy import PolicyDocument

NO_CONTROL = "none"

InspectionStatus = Literal["none", "waiting", "open", "paused", "pending_external", "signed"]
"""Where a declaration's inspection stands: nothing to inspect, waiting, being drafted (in the
draft's status), or signed."""


@dataclass(frozen=True, slots=True)
class Version:
    """One decided version of a declaration, with the policy it was decided under."""

    decision_id: str
    version: int
    decided_at: datetime
    channel: str
    control_type: str
    policy: PolicyDocument
    unheld_control_type: str | None = None
    """The control type before a standing held it; ``None`` when no standing did."""
    held: bool = False
    """A standing held it (ADR 0015), whether or not it raised anything."""


def _is_control(control_type: str, policy: PolicyDocument) -> bool:
    return control_type not in (policy.default_outcome.control_type, NO_CONTROL)


def controlled(version: Version) -> bool:
    """Whether the version's outcome calls for an inspection, and its own outcome did too."""
    own = version.unheld_control_type or version.control_type
    return _is_control(version.control_type, version.policy) and _is_control(own, version.policy)


def latest(versions: Sequence[Version]) -> Version:
    return max(versions, key=lambda version: version.version)


def controlling(versions: Sequence[Version]) -> Version:
    """The latest version when a standing held it; otherwise the strictest outcome: the highest
    channel rank under its own policy, then the latest."""
    newest = latest(versions)
    if newest.held:
        return newest

    def strictness(version: Version) -> tuple[int, int]:
        channels = version.policy.channels
        rank = channels.index(version.channel) if version.channel in channels else -1
        return rank, version.version

    return max(versions, key=strictness)


def first_controlled(versions: Sequence[Version], after: int = 0) -> Version | None:
    """The first version with a control outcome, if any, among those after version ``after``:
    with the version a report inspected, the one the declaration waits since again."""
    candidates = [v for v in versions if controlled(v) and v.version > after]
    return min(candidates, key=lambda version: version.version) if candidates else None


def inspection_status(
    versions: Sequence[Version], drafted: str | None, reported: int | None
) -> tuple[InspectionStatus, Version | None]:
    """Where the inspection of a declaration stands, and the version it waits since, as the
    waiting list says (``lists``): its draft's status while one is being drafted (``drafted``);
    otherwise waiting when a controlled version comes after the highest version a report inspected
    (``reported``), or any controlled version when there is no report; otherwise signed when it
    has a report, and ``none`` when it has neither."""
    if drafted is not None:
        return _drafted(drafted), None
    waits = first_controlled(versions, after=reported or 0)
    if waits is not None:
        return "waiting", waits
    return ("none" if reported is None else "signed"), None


_DRAFTED: dict[str, InspectionStatus] = {
    "open": "open",
    "paused": "paused",
    "pending_external": "pending_external",
}


def _drafted(status: str) -> InspectionStatus:
    drafted = _DRAFTED.get(status)
    if drafted is None:
        raise ValueError(f"an inspection being drafted cannot be '{status}'")
    return drafted
