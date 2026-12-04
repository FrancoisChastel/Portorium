from __future__ import annotations

import json
import time
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

from portorium.auth.jwks import MIN_REFRESH_INTERVAL_SECONDS, ThrottledJwks
from portorium.auth.keys import PlatformKeys
from portorium.auth.tokens import DEV_ISSUER, TokenVerifier
from portorium.errors import Unauthenticated
from portorium.settings import Settings
from tests.support import DEV_SECRET, make_settings, settings_values

ISSUER = "https://idp.test/realms/customs"
AUDIENCE = "portorium"
OIDC = {
    "auth_mode": "oidc",
    "oidc_issuer": ISSUER,
    "oidc_audience": AUDIENCE,
    "oidc_jwks_url": "https://idp.test/certs",
    "dev_auth_secret": None,
}


def _jwk(key: rsa.RSAPrivateKey, kid: str) -> jwt.PyJWK:
    return jwt.PyJWK.from_dict({**json.loads(RSAAlgorithm.to_jwk(key.public_key())), "kid": kid})


def _token(key: Any, kid: str | None, algorithm: str = "RS256", **claims: Any) -> str:
    now = int(time.time())
    payload = {"iss": ISSUER, "aud": AUDIENCE, "sub": "alice", "exp": now + 300} | claims
    return jwt.encode(payload, key, algorithm=algorithm, headers={"kid": kid} if kid else None)


class _Provider:
    """An identity provider's JWKS endpoint that counts how often it is fetched."""

    def __init__(self, keys: list[jwt.PyJWK]) -> None:
        self.published = keys
        self._cached = list(keys)
        self.fetches = 0

    def get_signing_keys(self, refresh: bool = False) -> list[jwt.PyJWK]:
        if refresh:
            self.fetches += 1
            self._cached = list(self.published)
        return self._cached


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture(scope="module")
def platform() -> PlatformKeys:
    return PlatformKeys.load(make_settings())


@pytest.fixture(scope="module")
def key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(scope="module")
def rotated() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def test_known_key_is_served_from_the_cache_without_refetching(key: rsa.RSAPrivateKey) -> None:
    provider = _Provider([_jwk(key, "k1")])
    jwks = ThrottledJwks(provider, _Clock())

    for _ in range(3):
        assert jwks.get_signing_key_from_jwt(_token(key, "k1")).key_id == "k1"

    assert provider.fetches == 0


def test_unknown_kid_triggers_one_refetch_which_finds_a_rotated_key(
    key: rsa.RSAPrivateKey, rotated: rsa.RSAPrivateKey
) -> None:
    provider = _Provider([_jwk(key, "k1")])
    jwks = ThrottledJwks(provider, _Clock())
    provider.published = [_jwk(key, "k1"), _jwk(rotated, "k2")]

    found = jwks.get_signing_key_from_jwt(_token(rotated, "k2"))

    assert (found.key_id, provider.fetches) == ("k2", 1)


def test_unknown_kids_cannot_make_the_core_refetch_more_than_once_a_minute(
    key: rsa.RSAPrivateKey,
) -> None:
    provider = _Provider([_jwk(key, "k1")])
    clock = _Clock()
    jwks = ThrottledJwks(provider, clock)

    for n in range(50):
        with pytest.raises(jwt.PyJWKClientError):
            jwks.get_signing_key_from_jwt(_token(key, f"made-up-{n}"))
        clock.now += 1
    assert provider.fetches == 1

    clock.now += MIN_REFRESH_INTERVAL_SECONDS
    with pytest.raises(jwt.PyJWKClientError):
        jwks.get_signing_key_from_jwt(_token(key, "made-up-again"))
    assert provider.fetches == 2
    assert MIN_REFRESH_INTERVAL_SECONDS == 60


def test_token_without_a_kid_matches_no_key(key: rsa.RSAPrivateKey) -> None:
    jwks = ThrottledJwks(_Provider([_jwk(key, "k1")]), _Clock())

    with pytest.raises(jwt.PyJWKClientError):
        jwks.get_signing_key_from_jwt(_token(key, None))


class _MustNotBeAsked:
    def get_signing_key_from_jwt(self, token: str | bytes) -> jwt.PyJWK:
        raise AssertionError("the key source was consulted for a token that should be refused")


@pytest.mark.parametrize(
    "token",
    [
        jwt.encode({"iss": ISSUER, "sub": "a", "exp": 9999999999}, "x" * 40, algorithm="HS256"),
        jwt.encode({"iss": ISSUER, "sub": "a", "exp": 9999999999}, "x" * 80, algorithm="HS512"),
        jwt.encode({"iss": ISSUER, "sub": "a", "exp": 9999999999}, "", algorithm="none"),
    ],
    ids=["HS256", "HS512", "none"],
)
def test_token_with_a_disallowed_algorithm_is_refused_before_any_key_lookup(
    platform: PlatformKeys, token: str
) -> None:
    verifier = TokenVerifier(make_settings(**OIDC), platform, _MustNotBeAsked())

    with pytest.raises(Unauthenticated):
        verifier.authenticate(token, lambda _: True)


def test_verifier_built_from_settings_uses_a_throttled_key_source(
    platform: PlatformKeys, key: rsa.RSAPrivateKey, monkeypatch: pytest.MonkeyPatch
) -> None:
    fetched: list[str] = []

    def fetch(client: jwt.PyJWKClient) -> Any:
        fetched.append(client.uri)
        return {"keys": [{**json.loads(RSAAlgorithm.to_jwk(key.public_key())), "kid": "k1"}]}

    monkeypatch.setattr(jwt.PyJWKClient, "fetch_data", fetch)
    verifier = TokenVerifier(make_settings(**OIDC), platform)

    principal = verifier.authenticate(_token(key, "k1", roles=["auditor"]), lambda _: True)
    for n in range(5):
        with pytest.raises(Unauthenticated):
            verifier.authenticate(_token(key, f"unknown-{n}"), lambda _: True)

    assert (principal.subject, principal.roles) == ("alice", frozenset({"auditor"}))
    assert fetched == ["https://idp.test/certs"] * 2


@pytest.mark.parametrize(
    ("overrides", "fragment"),
    [
        ({**OIDC, "oidc_issuer": None}, "PORTORIUM_OIDC_ISSUER"),
        ({**OIDC, "oidc_audience": None}, "PORTORIUM_OIDC_AUDIENCE"),
        ({**OIDC, "oidc_jwks_url": None}, "PORTORIUM_OIDC_JWKS_URL"),
        ({"auth_mode": "dev", "dev_auth_secret": None}, "PORTORIUM_DEV_AUTH_SECRET"),
    ],
    ids=["no-issuer", "no-audience", "no-jwks-url", "no-dev-secret"],
)
def test_verifier_refuses_to_be_built_from_incomplete_sign_in_settings(
    platform: PlatformKeys, overrides: dict[str, Any], fragment: str
) -> None:
    # model_construct skips validation: this is the state a future bug in Settings could produce.
    incomplete = Settings.model_construct(**settings_values(**overrides))

    with pytest.raises(ValueError, match=fragment):
        TokenVerifier(incomplete, platform)


def test_subject_longer_than_the_stored_column_is_refused(
    platform: PlatformKeys, key: rsa.RSAPrivateKey
) -> None:
    now = int(time.time())
    dev = TokenVerifier(make_settings(), platform)
    oidc = TokenVerifier(
        make_settings(**OIDC), platform, ThrottledJwks(_Provider([_jwk(key, "k1")]))
    )

    def dev_token(sub: str) -> str:
        claims = {"iss": DEV_ISSUER, "sub": sub, "roles": ["auditor"], "exp": now + 60}
        return jwt.encode(claims, DEV_SECRET, algorithm="HS256")

    assert dev.authenticate(dev_token("s" * 256), lambda _: True).subject == "s" * 256
    assert oidc.authenticate(_token(key, "k1", sub="s" * 256), lambda _: True).subject == "s" * 256
    with pytest.raises(Unauthenticated):
        dev.authenticate(dev_token("s" * 257), lambda _: True)
    with pytest.raises(Unauthenticated):
        oidc.authenticate(_token(key, "k1", sub="s" * 257), lambda _: True)
    with pytest.raises(Unauthenticated):
        dev.authenticate(platform.issue_token("s" * 257, "legal", [], 60).token, lambda _: True)
