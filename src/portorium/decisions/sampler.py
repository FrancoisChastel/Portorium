"""Deterministic, unpredictable sampling for the random control group.

The draw is ``HMAC-SHA256(seed, declaration_id)`` mapped to ``[0, 1)``:

* reproducible — anyone holding the seed can recompute a past draw;
* unpredictable — without the seed, a trader cannot tell whether a
  declaration will be selected, nor resubmit until it is not;
* the same for every version — the draw depends on the declaration id only, so
  amending or resubmitting gives no second draw. Each version is compared with
  the rate of its own segment, though: an amendment into a segment with a lower
  rate can leave that version unselected. Statistics keep the declaration in
  the control group at its first selected version (``portorium.index``).

The seed is a secret. Decisions record its public identifier (``seed_id``),
never the seed itself.
"""

from __future__ import annotations

import hashlib
import hmac

from pydantic import BaseModel, ConfigDict

from portorium.decisions.policy import RandomPolicy, segment_key
from portorium.declarations.models import Declaration

MIN_SEED_BYTES = 32


class RandomDraw(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    selected: bool
    seed_id: str
    segment: str
    rate: float
    draw: float


def uniform_draw(seed: bytes, declaration_id: str) -> float:
    if len(seed) < MIN_SEED_BYTES:
        raise ValueError(f"sampling seed must be at least {MIN_SEED_BYTES} bytes")
    digest = hmac.new(seed, declaration_id.encode("utf-8"), hashlib.sha256).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


def sample(policy: RandomPolicy, declaration: Declaration, seed: bytes, seed_id: str) -> RandomDraw:
    segment = segment_key(policy, declaration)
    rate = policy.rates.get(segment, policy.default_rate)
    draw = uniform_draw(seed, declaration.declaration_id)
    return RandomDraw(selected=draw < rate, seed_id=seed_id, segment=segment, rate=rate, draw=draw)
