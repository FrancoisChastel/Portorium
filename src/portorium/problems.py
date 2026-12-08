"""How the problems of an approved document are reported.

A document is checked as a whole, and every problem found is reported at once,
up to a limit, so a long document is not fixed one error per attempt and a
broken one does not produce an unreadable answer. Pure: values in, values out.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable

MAX_REPORTED_PROBLEMS = 20


def repeated(values: Iterable[str]) -> list[str]:
    """The values that appear more than once, in order of first appearance."""
    return [value for value, count in Counter(values).items() if count > 1]


def report(problems: list[str]) -> str:
    """The problems in one message, the first ``MAX_REPORTED_PROBLEMS`` of them."""
    shown = problems[:MAX_REPORTED_PROBLEMS]
    hidden = len(problems) - len(shown)
    suffix = f"; and {hidden} more" if hidden else ""
    return "; ".join(shown) + suffix
