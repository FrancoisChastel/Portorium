"""Weights: the inverse of the sampling rate times the inverse of the segment's response rate."""

from __future__ import annotations

import pytest

from portorium.statistics.weights import segment_responses, unrepresented, weight

MEMBERS = [
    ("A", True),
    ("A", True),
    ("A", False),
    ("A", True),
    ("B", True),
    ("C", False),
]
"""``(segment, responded)`` of six random checks."""


def test_responses_are_counted_per_segment() -> None:
    responses = segment_responses(MEMBERS)

    assert {segment: (r.members, r.responded) for segment, r in responses.items()} == {
        "A": (4, 3),
        "B": (1, 1),
        "C": (1, 0),
    }


@pytest.mark.parametrize(
    ("segment", "rate", "expected"),
    [("A", 0.05, 1 / 0.05 * 4 / 3), ("B", 0.5, 2.0)],
    ids=["rate-and-non-response", "rate-only"],
)
def test_a_respondent_weighs_its_inverse_rate_times_its_inverse_response(
    segment: str, rate: float, expected: float
) -> None:
    responses = segment_responses(MEMBERS)

    assert weight(rate, responses[segment], "inverse_rate") == pytest.approx(expected)


def test_unweighted_gives_every_respondent_one() -> None:
    assert weight(0.05, segment_responses(MEMBERS)["A"], "unweighted") == 1.0


def test_a_segment_without_a_respondent_carries_no_weight() -> None:
    with pytest.raises(ValueError, match="respondent"):
        weight(0.2, segment_responses(MEMBERS)["C"], "inverse_rate")


def test_a_segment_with_no_respondent_is_unrepresented() -> None:
    assert unrepresented(segment_responses(MEMBERS)) == ("C",)
