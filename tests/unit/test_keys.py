from __future__ import annotations

import base64
import hashlib
import json
import logging
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa

from portorium.auth.keys import PlatformKeys
from tests.support import PUBLIC_URL, make_settings


def _pem(key: rsa.RSAPrivateKey | ec.EllipticCurvePrivateKey) -> str:
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


def test_issued_token_verifies_against_the_published_jwks() -> None:
    keys = PlatformKeys.load(make_settings())
    before = datetime.now(UTC).replace(microsecond=0)

    issued = keys.issue_token("alice", "value-outlier", ["verifier"], 900)

    jwk = keys.jwks()["keys"][0]
    claims = jwt.decode(
        issued.token,
        jwt.PyJWK.from_dict(jwk).key,
        algorithms=["RS256"],
        audience="value-outlier",
        issuer=PUBLIC_URL,
    )
    assert jwt.get_unverified_header(issued.token) == {
        "alg": "RS256",
        "typ": "JWT",
        "kid": jwk["kid"],
    }
    assert (claims["sub"], claims["roles"], claims["jti"]) == ("alice", ["verifier"], issued.jti)
    assert claims["exp"] - claims["iat"] == 900
    assert before + timedelta(seconds=900) <= issued.expires_at
    assert issued.expires_at.tzinfo is UTC


def test_two_tokens_never_share_a_jti() -> None:
    keys = PlatformKeys.load(make_settings())

    first, second = (keys.issue_token("alice", "p-one", [], 60) for _ in range(2))

    assert first.jti != second.jti


def test_jwk_is_public_only_and_its_kid_is_the_rfc7638_thumbprint() -> None:
    keys = PlatformKeys.load(make_settings())

    jwk = keys.jwks()["keys"][0]

    canonical = json.dumps(
        {"e": jwk["e"], "kty": "RSA", "n": jwk["n"]}, sort_keys=True, separators=(",", ":")
    )
    thumbprint = base64.urlsafe_b64encode(hashlib.sha256(canonical.encode()).digest())
    assert jwk["kid"] == thumbprint.rstrip(b"=").decode()
    assert set(jwk) == {"kty", "n", "e", "alg", "use", "kid"}
    assert (jwk["alg"], jwk["use"]) == ("RS256", "sig")


def test_configured_key_is_loaded_even_with_escaped_newlines() -> None:
    pem = _pem(rsa.generate_private_key(public_exponent=65537, key_size=2048))

    plain = PlatformKeys.load(make_settings(signing_key_pem=pem))
    escaped = PlatformKeys.load(make_settings(signing_key_pem=pem.replace("\n", "\\n")))

    assert plain.jwks() == escaped.jwks()


def test_development_without_a_key_generates_one_and_warns(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING, logger="portorium.auth.keys"):
        first = PlatformKeys.load(make_settings(signing_key_pem=None))
        second = PlatformKeys.load(make_settings(signing_key_pem=None))

    assert first.kid != second.kid
    assert "ephemeral" in caplog.text


@pytest.mark.parametrize(
    "pem",
    [
        "not a key",
        _pem(rsa.generate_private_key(public_exponent=65537, key_size=1024)),  # noqa: S505
        _pem(ec.generate_private_key(ec.SECP256R1())),
    ],
    ids=["garbage", "rsa-1024", "elliptic-curve"],
)
def test_unusable_signing_key_stops_startup_without_echoing_it(pem: str) -> None:
    with pytest.raises(ValueError, match="PORTORIUM_SIGNING_KEY_PEM") as raised:
        PlatformKeys.load(make_settings(signing_key_pem=pem))

    assert pem not in str(raised.value)
