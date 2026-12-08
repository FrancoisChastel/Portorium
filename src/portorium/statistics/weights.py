"""Weights of the control group's members.

A member drawn at rate ``r`` stands for ``1 / r`` declarations of its segment. Members that did
not respond (never inspected, not performed, or inspected at an earlier version) are missing, and
those that did respond stand for them too: in a segment where ``k`` of ``m`` members responded,
each respondent's weight is multiplied by ``m / k``. That assumes the non-respondents of a
segment are like its respondents; the response rate shown with every figure says how much rests
on it.

    weight = 1 / rate  x  1 / (segment's response rate)

``unweighted`` gives every respondent a weight of 1: right when all segments share one rate and
respond alike, biased otherwise. A segment with members and no respondent cannot be weighted: it
is left out and named as unrepresented.

Pure: values in, values out.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from portorium.statistics.figures import Weighting
from portorium.statistics.units import Member


@dataclass(frozen=True, slots=True)
class SegmentResponse:
    members: int
    responded: int

    @property
    def share(self) -> float:
        return self.responded / self.members


def segment_responses(members: Iterable[Member]) -> dict[str, SegmentResponse]:
    """Members and respondents per segment, by segment."""
    counts: dict[str, tuple[int, int]] = {}
    for member in members:
        total, responded = counts.get(member.segment, (0, 0))
        counts[member.segment] = (total + 1, responded + int(member.responded))
    return {
        segment: SegmentResponse(members=total, responded=responded)
        for segment, (total, responded) in sorted(counts.items())
    }


def unrepresented(responses: Mapping[str, SegmentResponse]) -> tuple[str, ...]:
    """Segments with members but no respondent: no weight can stand for them."""
    return tuple(segment for segment, response in responses.items() if response.responded == 0)


def weight(member: Member, responses: Mapping[str, SegmentResponse], weighting: Weighting) -> float:
    """The weight of a member that responded."""
    if not member.responded:
        raise ValueError("Only a member that responded carries a weight.")
    if weighting == "unweighted":
        return 1.0
    return 1.0 / member.rate / responses[member.segment].share
