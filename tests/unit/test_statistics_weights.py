"""Weights: the inverse of the sampling rate times the inverse of the segment's response rate."""

from __future__ import annotations

import pytest

from portorium.statistics.units import Member
from portorium.statistics.weights import segment_responses, unrepresented, weight


def _member(segment: str, rate: float, responded: bool) -> Member:
    return Member(1, segment, rate, "orange", "documentary", responded)


MEMBERS = [
    _member("A", 0.05, True),
    _member("A", 0.05, True),
    _member("A", 0.05, False),
    _member("A", 0.05, True),
    _member("B", 0.5, True),
    _member("C", 0.2, False),
]


def test_responses_are_counted_per_segment() -> None:
    responses = segment_responses(MEMBERS)

    assert {segment: (r.members, r.responded) for segment, r in responses.items()} == {
        "A": (4, 3),
        "B": (1, 1),
        "C": (1, 0),
    }


@pytest.mark.parametrize(
    ("member", "expected"),
    [(MEMBERS[0], 1 / 0.05 * 4 / 3), (MEMBERS[4], 2.0)],
    ids=["rate-and-non-response", "rate-only"],
)
def test_a_respondent_weighs_its_inverse_rate_times_its_inverse_response(
    member: Member, expected: float
) -> None:
    assert weight(member, segment_responses(MEMBERS), "inverse_rate") == pytest.approx(expected)


def test_unweighted_gives_every_respondent_one() -> None:
    assert weight(MEMBERS[0], segment_responses(MEMBERS), "unweighted") == 1.0


def test_a_member_that_did_not_respond_carries_no_weight() -> None:
    with pytest.raises(ValueError, match="responded"):
        weight(MEMBERS[2], segment_responses(MEMBERS), "inverse_rate")


def test_a_segment_with_no_respondent_is_unrepresented() -> None:
    assert unrepresented(segment_responses(MEMBERS)) == ("C",)
