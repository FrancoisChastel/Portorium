"""A report's hash is signed with the platform key, as a compact JWS anyone can check.

A key id the configuration does not know makes the signature a mismatch (``unknown_key``); only a
key id the operator declared lost answers ``key_unavailable``.
"""

from __future__ import annotations

import base64
import json

import jwt
import pytest

from portorium.auth.keys import PlatformKeys
from portorium.reports.signature import (
    SIGNATURE_TYPE,
    check_signature,
    sign_report,
    signed_key_id,
)
from tests.support import PUBLIC_URL, make_settings

KEYS = PlatformKeys.load(make_settings())
OTHER = PlatformKeys.load(make_settings(signing_key_pem=None))
PUBLISHED = {KEYS.kid: KEYS.public_key}
HASH = "ab" * 32


def _segment(jws: str, index: int) -> object:
    part = jws.split(".")[index]
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


def test_the_signature_is_a_compact_jws_over_the_issuer_report_id_and_hash() -> None:
    signature = sign_report(KEYS, "R-1", HASH)

    assert signature.key_id == KEYS.kid
    assert SIGNATURE_TYPE == "vnd.portorium.report+jws"
    assert _segment(signature.jws, 0) == {"alg": "RS256", "kid": KEYS.kid, "typ": SIGNATURE_TYPE}
    assert _segment(signature.jws, 1) == {
        "iss": PUBLIC_URL,
        "report_id": "R-1",
        "report_sha256": HASH,
    }
    canonical = '{"iss":"' + PUBLIC_URL + '","report_id":"R-1","report_sha256":"' + HASH + '"}'
    encoded = base64.urlsafe_b64encode(canonical.encode()).rstrip(b"=").decode()
    assert signature.jws.split(".")[1] == encoded


def test_a_third_party_checks_it_with_the_published_jwk_alone() -> None:
    signature = sign_report(KEYS, "R-1", HASH)
    (jwk,) = KEYS.jwks()["keys"]

    payload = jwt.PyJWS().decode(signature.jws, jwt.PyJWK(jwk).key, algorithms=["RS256"])

    assert json.loads(payload)["report_sha256"] == HASH
    assert signed_key_id(signature.jws) == jwk["kid"]


def test_the_platform_checks_its_own_signature() -> None:
    assert check_signature(sign_report(KEYS, "R-1", HASH).jws, PUBLISHED, (), "R-1", HASH) == (
        "valid"
    )


@pytest.mark.parametrize(
    ("report_id", "report_sha256"),
    [("R-2", HASH), ("R-1", "cd" * 32)],
    ids=["another-report", "another-hash"],
)
def test_a_signature_of_another_report_or_hash_is_invalid(
    report_id: str, report_sha256: str
) -> None:
    jws = sign_report(KEYS, "R-1", HASH).jws

    assert check_signature(jws, PUBLISHED, (), report_id, report_sha256) == "invalid"


def _signed(payload: dict[str, object], typ: str = SIGNATURE_TYPE) -> str:
    body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    headers = {"kid": KEYS.kid, "typ": typ}
    return jwt.PyJWS().encode(body, KEYS.private_key, algorithm="RS256", headers=headers)


@pytest.mark.parametrize(
    "jws",
    [
        _signed(
            {"iss": PUBLIC_URL, "report_id": "R-1", "report_sha256": HASH}, "portorium-report+jws"
        ),
        _signed({"report_id": "R-1", "report_sha256": HASH}),
        _signed({"iss": 7, "report_id": "R-1", "report_sha256": HASH}),
        _signed({"iss": PUBLIC_URL, "report_id": "R-1", "report_sha256": HASH, "extra": 1}),
    ],
    ids=["another-type", "no-issuer", "issuer-not-a-text", "more-than-the-report"],
)
def test_a_payload_or_type_other_than_a_report_signature_s_is_invalid(jws: str) -> None:
    assert check_signature(jws, PUBLISHED, (), "R-1", HASH) == "invalid"


def test_a_tampered_or_malformed_signature_is_invalid() -> None:
    header, payload, signed = sign_report(KEYS, "R-1", HASH).jws.split(".")
    other_payload = sign_report(KEYS, "R-1", "cd" * 32).jws.split(".")[1]
    foreign = sign_report(OTHER, "R-1", HASH).jws.split(".")[2]

    candidates = [
        f"{header}.{other_payload}.{signed}",
        f"{header}.{payload}.{foreign}",
        "not-a-jws",
    ]

    for candidate in candidates:
        assert check_signature(candidate, PUBLISHED, (), "R-1", HASH) == "invalid"


def test_a_plugin_token_signed_with_the_same_key_is_not_a_report_signature() -> None:
    token = KEYS.issue_token("someone", "R-1", [], 60).token

    assert check_signature(token, PUBLISHED, (), "R-1", HASH) == "invalid"


def test_a_key_the_configuration_does_not_know_is_a_mismatch_not_unavailable() -> None:
    jws = sign_report(OTHER, "R-1", HASH).jws

    assert check_signature(jws, PUBLISHED, (), "R-1", HASH) == "unknown_key"


def test_only_a_key_declared_lost_is_unavailable() -> None:
    jws = sign_report(OTHER, "R-1", HASH).jws

    assert check_signature(jws, PUBLISHED, {OTHER.kid}, "R-1", HASH) == "key_unavailable"


def test_a_retired_key_still_checks_the_reports_it_signed() -> None:
    jws = sign_report(OTHER, "R-1", HASH).jws

    assert check_signature(jws, PUBLISHED | {OTHER.kid: OTHER.public_key}, (), "R-1", HASH) == (
        "valid"
    )
