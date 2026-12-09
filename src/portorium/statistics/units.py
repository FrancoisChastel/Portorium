"""What statistics know of each declaration as of a time, and when an inspection counts.

``queries`` assembles one ``DeclarationRow`` per declaration that is in the control group, was
flagged by a rule version or a signal threshold, or has a report. A row holds:

- ``member``: its membership of the control group (``index.control_group``), at its first
  selected version, with that version's segment, rate, channel and control type, the random
  control type of the policy it was drawn under, and every version decided by then with its rule
  set and policy version, which say which rule versions and thresholds could have flagged it;
- ``flags``: for each rule version and signal threshold that flagged any of its versions decided
  by then, the first version flagged, with its segment, channel and control type;
- ``report``: its latest report signed by then: the version inspected, the result, the control
  performed and whether a finding was a material irregularity (an infraction of medium or high
  severity).

A report is **usable** when its result is ``compliant`` or ``irregularity``. ``not_performed``
says nothing; ``inconclusive`` says nothing about irregularity either. Both are non-response, and
inconclusive reports are counted apart in every cell.

Pure: values in, values out.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

NOT_PERFORMED = "not_performed"
INCONCLUSIVE = "inconclusive"
IRREGULARITY = "irregularity"
USABLE = frozenset({"compliant", IRREGULARITY})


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
class Decided:
    """One decided version: the rule set it evaluated and the policy it was decided under."""

    version: int
    rule_set: str
    policy_version: int


@dataclass(frozen=True, slots=True)
class Evaluated:
    """Where a rule version or a threshold was evaluated: the rule sets that hold the rule
    version, or the policy versions that hold the threshold."""

    rule_sets: frozenset[str] = frozenset()
    policies: frozenset[int] = frozenset()

    def covers(self, decided: Decided) -> bool:
        return decided.rule_set in self.rule_sets or decided.policy_version in self.policies


@dataclass(frozen=True, slots=True)
class Member:
    """Membership of the control group, at the first selected version."""

    version: int
    segment: str
    rate: float
    channel: str
    control_type: str
    random_control_type: str
    """The control type the policy gives random checks: the only one with a random reference."""
    decided: tuple[Decided, ...] = ()
    """Every version decided by ``as_of``, by version."""


@dataclass(frozen=True, slots=True)
class Report:
    """The latest report signed by ``as_of``."""

    version: int
    """The declaration version inspected."""
    result: str
    control_performed: str
    material_irregularity: bool
    """A finding is an infraction of medium or high severity."""

    @property
    def irregular(self) -> bool:
        return self.result == IRREGULARITY

    @property
    def usable(self) -> bool:
        return self.result in USABLE

    @property
    def inconclusive(self) -> bool:
        return self.result == INCONCLUSIVE


@dataclass(frozen=True, slots=True)
class DeclarationRow:
    declaration_id: str
    member: Member | None = None
    flags: Mapping[FlagKey, Flag] = field(default_factory=dict)
    report: Report | None = None

    def member_report(self) -> Report | None:
        """The report about the version drawn: performed, and of the first selected version or a
        later one. Usable or inconclusive; ``None`` otherwise."""
        report = self.report
        if self.member is None or report is None or report.result == NOT_PERFORMED:
            return None
        return report if report.version >= self.member.version else None

    def census_report(self, key: FlagKey) -> Report | None:
        """The report that tells whether ``key`` flagged rightly: performed, and of the version
        it first flagged or a later one. An earlier inspection says nothing about it."""
        flag, report = self.flags.get(key), self.report
        if flag is None or report is None or report.result == NOT_PERFORMED:
            return None
        return report if report.version >= flag.version else None

    def flagged_before(self, key: FlagKey, report: Report) -> bool:
        """``key`` flagged the version ``report`` inspected or an earlier one."""
        flag = self.flags.get(key)
        return flag is not None and flag.version <= report.version

    def evaluated_by(self, evaluated: Evaluated, report: Report | None) -> bool:
        """The member had a version, up to the one inspected, that ``evaluated`` covers."""
        if self.member is None:
            return False
        limit = report.version if report is not None else None
        return any(
            evaluated.covers(decided) and (limit is None or decided.version <= limit)
            for decided in self.member.decided
        )
