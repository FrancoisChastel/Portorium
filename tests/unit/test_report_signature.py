"""A report's hash is signed with the platform key, as a compact JWS anyone can check."""

from __future__ import annotations

import base64
import json

import jwt
import pytest

from portorium.auth.keys import PlatformKeys
from portorium.reports.signature import (
    SIGNATURE_TYPE,
    check_signature,
    published_keys,
    sign_report,
    signed_key_id,
)
from tests.support import make_settings

KEYS = PlatformKeys.load(make_settings())
HASH = "ab" * 32


def _segment(jws: str, index: int) -> object:
    part = jws.split(".")[index]
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


def test_the_signature_is_a_compact_jws_over_the_report_id_and_hash() -> None:
    signature = sign_report(KEYS, "R-1", HASH)

    assert signature.key_id == KEYS.kid
    assert _segment(signature.jws, 0) == {"alg": "RS256", "kid": KEYS.kid, "typ": SIGNATURE_TYPE}
    assert _segment(signature.jws, 1) == {"report_id": "R-1", "report_sha256": HASH}
    assert (
        signature.jws.split(".")[1]
        == base64.urlsafe_b64encode(b'{"report_id":"R-1","report_sha256":"' + HASH.encode() + b'"}')
        .rstrip(b"=")
        .decode()
    )


def test_a_third_party_checks_it_with_the_published_jwk_alone() -> None:
    signature = sign_report(KEYS, "R-1", HASH)
    (jwk,) = KEYS.jwks()["keys"]

    key = jwt.PyJWK(jwk).key
    payload = jwt.PyJWS().decode(signature.jws, key, algorithms=["RS256"])

    assert json.loads(payload) == {"report_id": "R-1", "report_sha256": HASH}
    assert signed_key_id(signature.jws) == jwk["kid"]


def test_the_platform_checks_its_own_signature() -> None:
    signature = sign_report(KEYS, "R-1", HASH)

    assert check_signature(signature.jws, published_keys(KEYS), "R-1", HASH) == "valid"


@pytest.mark.parametrize(
    ("report_id", "report_sha256"),
    [("R-2", HASH), ("R-1", "cd" * 32)],
    ids=["another-report", "another-hash"],
)
def test_a_signature_of_another_report_or_hash_is_invalid(
    report_id: str, report_sha256: str
) -> None:
    signature = sign_report(KEYS, "R-1", HASH)

    assert check_signature(signature.jws, published_keys(KEYS), report_id, report_sha256) == (
        "invalid"
    )


def test_a_tampered_or_malformed_signature_is_invalid() -> None:
    header, payload, signed = sign_report(KEYS, "R-1", HASH).jws.split(".")
    other_payload = sign_report(KEYS, "R-1", "cd" * 32).jws.split(".")[1]
    other_key = PlatformKeys.load(make_settings(signing_key_pem=None))
    foreign = sign_report(other_key, "R-1", HASH).jws.split(".")[2]

    candidates = [
        f"{header}.{other_payload}.{signed}",
        f"{header}.{payload}.{foreign}",
        "not-a-jws",
    ]

    for candidate in candidates:
        assert check_signature(candidate, published_keys(KEYS), "R-1", HASH) == "invalid"


def test_a_plugin_token_signed_with_the_same_key_is_not_a_report_signature() -> None:
    token = KEYS.issue_token("someone", "R-1", [], 60).token

    assert check_signature(token, published_keys(KEYS), "R-1", HASH) == "invalid"


def test_a_key_that_is_no_longer_published_is_unavailable_not_invalid() -> None:
    signature = sign_report(KEYS, "R-1", HASH)
    rotated = PlatformKeys.load(make_settings(signing_key_pem=None))

    assert check_signature(signature.jws, published_keys(rotated), "R-1", HASH) == (
        "key_unavailable"
    )
