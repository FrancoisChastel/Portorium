"""The decision policy: how independent signals are composed into one channel.

The policy is data, versioned and approved like a rule, never buried in code.
It defines the administration's own vocabulary (channels and control types,
ordered from least to most strict), the thresholds at which a plugin signal
calls for a channel, and the random control group. See
``docs/decision-policy.md``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from portorium.declarations.models import Declaration, Flow
from portorium.rules.models import Code

SignalName = Annotated[
    str, StringConstraints(pattern=r"^[a-z][a-z0-9-]{1,62}\.[a-z][a-z0-9_]{0,62}$")
]
"""``<plugin id>.<signal name>``, e.g. ``ml-scorer.p_fraud``."""

Rate = Annotated[float, Field(ge=0.0, le=1.0)]
SegmentField = Literal["office", "flow", "regime_code", "hs_chapter"]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Outcome(_Frozen):
    channel: Code
    control_type: Code


class SignalThreshold(_Frozen):
    """When ``signal`` reaches ``at_least``, the declaration warrants this outcome."""

    signal: SignalName
    at_least: Rate
    channel: Code
    control_type: Code

    def met_by(self, signals: Mapping[str, float]) -> bool:
        """An absent signal meets no threshold: it is not assumed low, nor high."""
        score = signals.get(self.signal)
        return score is not None and score >= self.at_least


SEGMENT_SEPARATOR = ":"
_FLOWS = frozenset(flow.value for flow in Flow)
_CHAPTER_DIGITS = 2


def _default_segments() -> list[SegmentField]:
    return ["office", "flow"]


def _segment_part_problem(field: SegmentField, part: str) -> str | None:
    if not part:
        return f"the {field} part is empty"
    if field == "flow" and part not in _FLOWS:
        return f"'{part}' is not a flow ({', '.join(sorted(_FLOWS))})"
    if field == "hs_chapter" and not (len(part) == _CHAPTER_DIGITS and part.isdigit()):
        return f"'{part}' is not a two-digit hs_chapter"
    return None


class RandomPolicy(_Frozen):
    """The random control group.

    Selection is uniform within a segment and independent of every other
    layer. A selected declaration is raised to at least ``channel``.
    """

    default_rate: Rate
    segment_by: list[SegmentField] = Field(default_factory=_default_segments, min_length=1)
    rates: dict[str, Rate] = Field(default_factory=dict)
    channel: Code
    control_type: Code

    @model_validator(mode="after")
    def _rate_keys_name_real_segments(self) -> RandomPolicy:
        """A key that cannot match any declaration would silently leave its
        segment on the default rate, so it is refused instead."""
        for key in self.rates:
            parts = key.split(SEGMENT_SEPARATOR)
            if len(parts) != len(self.segment_by):
                noun = "part" if len(self.segment_by) == 1 else "parts"
                layout = SEGMENT_SEPARATOR.join(self.segment_by)
                raise ValueError(
                    f"rates key '{key}' must have {len(self.segment_by)} "
                    f"colon-separated {noun} ({layout})"
                )
            for field, part in zip(self.segment_by, parts, strict=True):
                if (problem := _segment_part_problem(field, part)) is not None:
                    raise ValueError(f"rates key '{key}': {problem}")
        return self


class PolicyDocument(_Frozen):
    channels: list[Code] = Field(min_length=2, max_length=8)
    """Ordered from least to most strict. The first is the default outcome."""
    control_types: list[Code] = Field(min_length=1, max_length=12)
    """Ordered from least to most strict. The first is the default outcome."""
    signal_thresholds: list[SignalThreshold] = Field(default_factory=list, max_length=64)
    random: RandomPolicy

    @model_validator(mode="after")
    def _vocabulary_is_consistent(self) -> PolicyDocument:
        for name, codes in (("channels", self.channels), ("control_types", self.control_types)):
            if len(codes) != len(set(codes)):
                raise ValueError(f"{name} must not contain duplicates")
        outcomes = [(t.channel, t.control_type) for t in self.signal_thresholds]
        outcomes.append((self.random.channel, self.random.control_type))
        for channel, control_type in outcomes:
            if channel not in self.channels:
                raise ValueError(f"unknown channel '{channel}'")
            if control_type not in self.control_types:
                raise ValueError(f"unknown control type '{control_type}'")
        if self.random.channel == self.channels[0]:
            raise ValueError("random.channel must be stricter than the default channel")
        return self

    @property
    def default_outcome(self) -> Outcome:
        return Outcome(channel=self.channels[0], control_type=self.control_types[0])

    def channel_rank(self, channel: str) -> int:
        return self.channels.index(channel)

    def control_rank(self, control_type: str) -> int:
        return self.control_types.index(control_type)

    def knows(self, channel: str, control_type: str) -> bool:
        return channel in self.channels and control_type in self.control_types


def segment_key(policy: RandomPolicy, declaration: Declaration) -> str:
    """The sampling segment a declaration belongs to, e.g. ``NBO:import``."""
    values: dict[SegmentField, str] = {
        "office": declaration.office,
        "flow": declaration.flow.value,
        "regime_code": declaration.regime_code or "-",
        "hs_chapter": declaration.dominant_line().hs_code[:2],
    }
    return SEGMENT_SEPARATOR.join(values[field] for field in policy.segment_by)
