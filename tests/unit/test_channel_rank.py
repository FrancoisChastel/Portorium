"""Where a channel stands in its policy, from which the console colours it (ADR 0010)."""

from __future__ import annotations

import pytest

from portorium.decisions.policy import PolicyDocument
from portorium.decisions.ranks import ChannelRank, channel_rank
from tests.factories import policy

THREE = policy()
TWO = policy(
    channels=["green", "red"],
    signal_thresholds=[],
    random={"default_rate": 0.0, "channel": "red", "control_type": "documentary"},
)


@pytest.mark.parametrize(
    ("channel", "document", "expected"),
    [
        ("green", THREE, ChannelRank(rank=0, highest=2)),
        ("orange", THREE, ChannelRank(rank=1, highest=2)),
        ("red", THREE, ChannelRank(rank=2, highest=2)),
        ("red", TWO, ChannelRank(rank=1, highest=1)),
    ],
    ids=["default", "between", "strictest", "strictest-of-two"],
)
def test_a_channel_ranks_by_its_place_in_the_policy_not_by_its_code(
    channel: str, document: PolicyDocument, expected: ChannelRank
) -> None:
    assert channel_rank(channel, document) == expected


def test_a_channel_the_policy_does_not_define_has_no_rank() -> None:
    assert channel_rank("purple", THREE) is None
