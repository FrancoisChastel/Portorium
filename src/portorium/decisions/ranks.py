"""Where a channel stands in its policy's order.

The console colours a channel from its rank in the policy, never from its code (ADR 0010): the
default channel is calm and the strictest is the alert. A rank depends only on the channel and the
policy, never on the random draw, so it may be shown to officers.

Pure: values in, values out.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from portorium.decisions.policy import PolicyDocument


class ChannelRank(BaseModel):
    model_config = ConfigDict(frozen=True)

    rank: int
    """The channel's place in the policy's channels, from least to most strict: 0 is the
    default outcome."""
    highest: int
    """The rank of the policy's strictest channel."""


def channel_rank(channel: str, policy: PolicyDocument) -> ChannelRank | None:
    """``None`` for a channel the policy does not define."""
    if channel not in policy.channels:
        return None
    return ChannelRank(rank=policy.channel_rank(channel), highest=len(policy.channels) - 1)
