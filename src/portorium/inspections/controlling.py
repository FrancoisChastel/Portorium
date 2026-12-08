"""Which decisions of a declaration an inspection follows.

An inspection is of a declaration. It is opened on the declaration's **latest** decided version,
whose snapshot the officer corrects, and follows its **controlling** decision: the strictest
control outcome among its versions so far, the highest channel by the rank its policy gives it,
ties going to the latest version. An amendment can therefore never lower the control an officer
is told to perform. A declaration waits for an inspection from its first version with a control
outcome: a control type other than its policy's default and other than ``none``.

Pure: values in, values out.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from portorium.decisions.policy import PolicyDocument

NO_CONTROL = "none"


@dataclass(frozen=True, slots=True)
class Version:
    """One decided version of a declaration, with the policy it was decided under."""

    decision_id: str
    version: int
    decided_at: datetime
    channel: str
    control_type: str
    policy: PolicyDocument


def controlled(version: Version) -> bool:
    """Whether the version's outcome calls for an inspection."""
    default = version.policy.default_outcome.control_type
    return version.control_type not in (default, NO_CONTROL)


def latest(versions: Sequence[Version]) -> Version:
    return max(versions, key=lambda version: version.version)


def controlling(versions: Sequence[Version]) -> Version:
    """The strictest outcome: the highest channel rank under its own policy, then the latest."""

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
