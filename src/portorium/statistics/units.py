"""What statistics know of each declaration as of a time, and when an inspection counts.

``queries`` assembles one ``DeclarationRow`` per declaration that is in the control group, was
flagged by a rule version or a signal threshold, or has a report. A row holds:

- ``member``: the declaration's membership of the control group (``index.control_group``), at its
  first selected version, with that version's segment, rate, channel and control type, and
  whether its latest report is a response;
- ``flags``: for each rule version and signal threshold that flagged any of its versions decided
  by then, the first version flagged, with its segment, channel and control type;
- ``report``: its latest report signed by then: the version inspected, the result, the control
  performed and whether a finding was a material infraction.

Pure: values in, values out.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

NOT_PERFORMED = "not_performed"
IRREGULARITY = "irregularity"


@dataclass(frozen=True, slots=True, order=True)
class RuleKey:
    rule_id: str
    version: int


@dataclass(frozen=True, slots=True, order=True)
class ThresholdKey:
    """A threshold of a policy: met when ``signal`` scores at least ``at_least``. The same four
    values in two policy versions are the same threshold."""

    signal: str
    at_least: float
    channel: str
    control_type: str


FlagKey = RuleKey | ThresholdKey


@dataclass(frozen=True, slots=True)
class Flag:
    """The first decided version a rule version or a threshold flagged."""

    version: int
    segment: str
    channel: str
    control_type: str


@dataclass(frozen=True, slots=True)
class Member:
    """Membership of the control group, at the first selected version."""

    version: int
    segment: str
    rate: float
    channel: str
    control_type: str
    responded: bool
    """Its latest report is a response: performed, and of this version or a later one."""


@dataclass(frozen=True, slots=True)
class Report:
    """The latest report signed by ``as_of``."""

    version: int
    """The declaration version inspected."""
    result: str
    control_performed: str
    material: bool
    """A finding is an infraction of medium or high severity."""

    @property
    def irregular(self) -> bool:
        return self.result == IRREGULARITY


@dataclass(frozen=True, slots=True)
class DeclarationRow:
    declaration_id: str
    member: Member | None = None
    flags: Mapping[FlagKey, Flag] = field(default_factory=dict)
    report: Report | None = None

    def member_report(self) -> Report | None:
        """The report that is the member's outcome, or ``None`` for non-response."""
        if self.member is None or not self.member.responded:
            return None
        return self.report

    def census_report(self, key: FlagKey) -> Report | None:
        """The report that tells whether ``key`` flagged rightly: performed, and of the version
        it first flagged or a later one. An earlier inspection says nothing about it."""
        flag, report = self.flags.get(key), self.report
        if flag is None or report is None or report.result == NOT_PERFORMED:
            return None
        return report if report.version >= flag.version else None
