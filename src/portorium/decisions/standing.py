"""What a declaration's lower versions were given, which a new version may not go below (ADR 0015).

A control, once ordered, stands: an amendment never lowers an outcome. The **standing** of a
version is the strictest channel and the strictest control type given to any lower version of the
declaration, each in the order of the policy the version is decided under, and ``engine.hold``
raises the version's outcome to at least it. Every lower version counts, not only the one before:
decisions stored before ADR 0015 were not held, so a later version may have been given less than
an earlier one.

- A lower version's channel or control type that is its own policy's default gives nothing.
- A code the current policy defines takes its rank there. One it does not define gives the current
  policy's strictest, with a warning: a policy that drops a code cannot release what it held.
- A part that gives nothing above the current policy's default is that default, which raises
  nothing. There is a standing only when one part is above it, and it stands since the lowest
  version that gave such a part.

This module is pure: values in, values out.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field

from portorium.decisions.policy import Outcome, PolicyDocument
from portorium.rules.models import Code


class Standing(BaseModel):
    """The floor a version's outcome is held at, in the codes of the policy it is decided under."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    since_version: int
    """The lowest version that gave a part of it."""
    channel: Code
    control_type: Code
    warnings: list[str] = Field(default_factory=list)
    """One per code a lower version was given that the policy does not define."""


@dataclass(frozen=True, slots=True)
class Given:
    """A lower version's stored outcome, and the policy it was decided under."""

    version: int
    outcome: Outcome
    policy: PolicyDocument


def _carried(code: str, own: Sequence[str], current: Sequence[str]) -> str:
    """The code ``code`` stands as in ``current``: its default when ``code`` was ``own``'s
    default, ``code`` itself when ``current`` defines it, and ``current``'s strictest otherwise."""
    if code == own[0]:
        return current[0]
    return code if code in current else current[-1]


def _unknown(version: int, part: str, code: str, strictest: str) -> str:
    return (
        f"Version {version} was given the {part} '{code}', which the policy does not define: "
        f"the standing takes its strictest {part}, '{strictest}'."
    )


def _carried_outcome(given: Given, policy: PolicyDocument) -> tuple[Outcome, list[str]]:
    """What ``given`` stands as under ``policy``, with a warning per code ``policy`` lacks."""
    parts = (
        ("channel", given.outcome.channel, given.policy.channels, policy.channels),
        (
            "control type",
            given.outcome.control_type,
            given.policy.control_types,
            policy.control_types,
        ),
    )
    channel, control_type = (_carried(code, own, current) for _, code, own, current in parts)
    warnings = [
        _unknown(given.version, part, code, current[-1])
        for part, code, own, current in parts
        if code != own[0] and code not in current
    ]
    return Outcome(channel=channel, control_type=control_type), warnings


def standing_of(lower: Sequence[Given], policy: PolicyDocument) -> Standing | None:
    """The standing the lower versions ``lower`` give a version decided under ``policy``, or
    ``None`` when none of them gave anything above ``policy``'s default outcome."""
    default = policy.default_outcome
    channel, control_type = default.channel, default.control_type
    since: int | None = None
    warnings: list[str] = []
    for given in sorted(lower, key=lambda item: item.version):
        carried, unknown = _carried_outcome(given, policy)
        if since is None and carried != default:
            since = given.version
        channel = max(channel, carried.channel, key=policy.channel_rank)
        control_type = max(control_type, carried.control_type, key=policy.control_rank)
        warnings += unknown
    if since is None:
        return None
    return Standing(
        since_version=since, channel=channel, control_type=control_type, warnings=warnings
    )
