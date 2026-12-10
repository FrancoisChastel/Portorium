"""How many random inspections measure a base rate to a given precision, and the inverse.

Worked by hand: a base rate of 3% to within 1 point at 95% needs about
z^2 p (1 - p) / h^2 = 1.96^2 * 0.03 * 0.97 / 0.01^2 = 1118 inspections by the textbook formula.
Wilson's interval, which is the one shown, is a little wider at such a low rate, so it needs a
few more: the smallest n whose Wilson half-width at p = 0.03 is at most 0.01.
"""

from __future__ import annotations

import pytest

from portorium.statistics.intervals import wilson
from portorium.statistics.power import half_width, required_inspections


def _half(share: float, n: int, confidence: float) -> float:
    interval = wilson(share * n, n, confidence)
    return (interval.upper - interval.lower) / 2


def test_three_percent_to_one_point_needs_a_little_more_than_the_textbook_formula() -> None:
    needed = required_inspections(0.03, 0.01, 0.95)

    assert 1118 <= needed <= 1200
    assert _half(0.03, needed, 0.95) <= 0.01 < _half(0.03, needed - 1, 0.95)


@pytest.mark.parametrize(
    ("share", "target", "confidence"),
    [(0.5, 0.05, 0.95), (0.1, 0.02, 0.9), (0.0, 0.01, 0.95), (1.0, 0.01, 0.99), (0.2, 0.2, 0.8)],
)
def test_the_answer_is_the_smallest_count_that_reaches_the_half_width(
    share: float, target: float, confidence: float
) -> None:
    needed = required_inspections(share, target, confidence)

    assert half_width(share, needed, confidence) <= target
    assert needed == 1 or half_width(share, needed - 1, confidence) > target


def test_the_inverse_is_the_half_width_of_wilsons_interval() -> None:
    assert half_width(0.03, 500, 0.95) == pytest.approx(_half(0.03, 500, 0.95))
    assert half_width(0.03, 500, 0.99) > half_width(0.03, 500, 0.95)
    assert half_width(0.03, 2000, 0.95) < half_width(0.03, 500, 0.95)


@pytest.mark.parametrize(
    ("share", "target"), [(-0.1, 0.01), (1.1, 0.01), (0.03, 0.0), (0.03, 0.5), (0.03, -0.01)]
)
def test_required_inspections_refuses_what_has_no_answer(share: float, target: float) -> None:
    with pytest.raises(ValueError, match=r"half-width|base rate"):
        required_inspections(share, target, 0.95)


@pytest.mark.parametrize(("share", "inspections"), [(0.03, 0), (-0.1, 10), (1.5, 10)])
def test_half_width_refuses_what_has_no_answer(share: float, inspections: int) -> None:
    with pytest.raises(ValueError, match=r"inspections|base rate"):
        half_width(share, inspections, 0.95)
