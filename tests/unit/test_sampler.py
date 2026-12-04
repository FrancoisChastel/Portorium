from __future__ import annotations

import hashlib
import hmac

import pytest

from portorium.decisions.policy import RandomPolicy, segment_key
from portorium.decisions.sampler import sample, uniform_draw
from tests.factories import SEED, SEED_ID, declaration, line

KNOWN_SEED = b"0123456789abcdef0123456789abcdef"
KNOWN_ID = "D-2026-000001"


def _expected_draw(seed: bytes, declaration_id: str) -> float:
    digest = hmac.new(seed, declaration_id.encode("utf-8"), hashlib.sha256).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


def test_draw_is_the_documented_hmac_formula() -> None:
    draw = uniform_draw(KNOWN_SEED, KNOWN_ID)

    assert draw == _expected_draw(KNOWN_SEED, KNOWN_ID)
    assert 0.0 <= draw < 1.0


def test_draw_uses_the_first_eight_digest_bytes_big_endian() -> None:
    digest = hmac.new(KNOWN_SEED, KNOWN_ID.encode(), hashlib.sha256).hexdigest()

    assert uniform_draw(KNOWN_SEED, KNOWN_ID) == int(digest[:16], 16) / 2**64
    assert uniform_draw(KNOWN_SEED, KNOWN_ID) != int(digest[-16:], 16) / 2**64


@pytest.mark.parametrize(
    ("seed", "declaration_id"),
    [(KNOWN_SEED, "D-2026-000002"), (KNOWN_SEED[::-1], KNOWN_ID)],
    ids=["another-declaration", "another-seed"],
)
def test_draw_changes_with_the_declaration_id_and_with_the_seed(
    seed: bytes, declaration_id: str
) -> None:
    assert uniform_draw(seed, declaration_id) != uniform_draw(KNOWN_SEED, KNOWN_ID)


def test_selection_is_strictly_below_the_rate() -> None:
    declared = declaration()
    draw = _expected_draw(SEED, declared.declaration_id)

    def selected(rate: float) -> bool:
        policy = RandomPolicy(default_rate=rate, channel="orange", control_type="documentary")
        return sample(policy, declared, SEED, SEED_ID).selected

    assert selected(draw) is False
    assert selected(min(1.0, draw + 1e-9)) is True
    assert selected(0.0) is False
    assert selected(1.0) is True


def test_sample_records_seed_id_segment_rate_and_draw() -> None:
    declared = declaration()
    policy = RandomPolicy(
        default_rate=0.1,
        rates={"NBO:import": 0.25},
        channel="orange",
        control_type="documentary",
    )

    drawn = sample(policy, declared, SEED, SEED_ID)

    assert (drawn.seed_id, drawn.segment, drawn.rate) == (SEED_ID, "NBO:import", 0.25)
    assert drawn.draw == _expected_draw(SEED, declared.declaration_id)


@pytest.mark.parametrize(
    ("segment_by", "overrides", "expected"),
    [
        (["office", "flow"], {}, "NBO:import"),
        (["regime_code"], {}, "IM4"),
        (["regime_code"], {"regime_code": None}, "-"),
        (["flow", "regime_code", "office"], {"regime_code": None}, "import:-:NBO"),
        (["hs_chapter"], {}, "64"),
        (
            ["hs_chapter", "office"],
            {
                "line_items": [
                    line(1, hs_code="64039900", customs_value="10"),
                    line(2, hs_code="85171200", customs_value="9000"),
                ]
            },
            "85:NBO",
        ),
    ],
    ids=["default", "regime", "no-regime", "three-parts", "chapter", "dominant-line-chapter"],
)
def test_segment_key_is_built_from_the_listed_fields_in_order(
    segment_by: list[str], overrides: dict[str, object], expected: str
) -> None:
    policy = RandomPolicy.model_validate(
        {
            "default_rate": 0.0,
            "segment_by": segment_by,
            "channel": "orange",
            "control_type": "documentary",
        }
    )

    assert segment_key(policy, declaration(**overrides)) == expected
