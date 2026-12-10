"""Which engine versions held every decision at its standing (ADR 0015), by PEP 440.

Verification derives the standing of every decision such an engine stored, so that one stored
without it is a mismatch. Decisions of 0.1 were not held. A version that does not parse is not
believed either way: the decision's audit entry binds the version it was stored with.
"""

from __future__ import annotations

import pytest

from portorium.decisions.service import ENGINE_VERSION
from portorium.decisions.verification import holds_a_standing


@pytest.mark.parametrize(
    ("engine_version", "expected"),
    [
        ("0.1.0", False),
        ("0.1.9", False),
        ("0.2.0.dev0", True),
        ("0.2.0a1", True),
        ("0.2.0", True),
        ("0.2.1", True),
        ("0.10.0", True),
        ("1.0", True),
        ("0.2.0.dev0+build.7", True),
        ("0.2.0-dev0", True),
        ("not a version", False),
        ("", False),
        (None, False),
    ],
)
def test_an_engine_holds_from_the_first_development_release_of_0_2(
    engine_version: object, expected: bool
) -> None:
    assert holds_a_standing(engine_version) is expected


def test_this_engine_holds() -> None:
    assert holds_a_standing(ENGINE_VERSION) is True
