from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from jwt.algorithms import ECAlgorithm, RSAAlgorithm

from portorium.auth.keys import SERVICE_SUBJECT, PlatformKeys
from portorium.auth.tokens import DEV_ALGORITHM, DEV_ISSUER, TokenVerifier, issue_dev_token
from portorium.errors import Unauthenticated
from portorium.settings import Settings
from tests.support import DEV_SECRET, PUBLIC_URL, VERIFIER, make_settings

OIDC_ISSUER = "https://idp.test/realms/customs"
OIDC_AUDIENCE = "portorium"
PLUGIN = "legal-assistant"


def _enabled(plugin_id: str) -> bool:
    return plugin_id == PLUGIN


def _claims(**overrides: Any) -> dict[str, Any]:
    now = int(time.time())
    base = {"sub": "alice", "roles": ["verifier"], "iat": now, "exp": now + 300}
    return {key: value for key, value in (base | overrides).items() if value is not None}


def _dev_token(**overrides: Any) -> str:
    claims = _claims(**({"iss": DEV_ISSUER} | overrides))
    return jwt.encode(claims, DEV_SECRET, algorithm="HS256")


def _hand_signed_hs256(claims: dict[str, Any], secret: bytes) -> str:
    """PyJWT refuses to sign HS256 with a PEM key, which is exactly what an attacker would do."""

    def encode(part: dict[str, Any]) -> bytes:
        return base64.urlsafe_b64encode(json.dumps(part).encode()).rstrip(b"=")

    signing_input = encode({"alg": "HS256", "typ": "JWT"}) + b"." + encode(claims)
    signature = hmac.new(secret, signing_input, hashlib.sha256).digest()
    return (signing_input + b"." + base64.urlsafe_b64encode(signature).rstrip(b"=")).decode()


def _public_pem(key: rsa.RSAPrivateKey) -> bytes:
    return key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )


class _Jwks:
    """Stands in for the identity provider's JWKS endpoint."""

    def __init__(self, key: rsa.RSAPrivateKey | ec.EllipticCurvePrivateKey | None) -> None:
        self._key = key

    def get_signing_key_from_jwt(self, token: str | bytes) -> jwt.PyJWK:
        if self._key is None:
            raise jwt.PyJWKClientError("no matching key")
        public = self._key.public_key()
        if isinstance(public, rsa.RSAPublicKey):
            return jwt.PyJWK.from_dict(json.loads(RSAAlgorithm.to_jwk(public)))
        return jwt.PyJWK.from_dict(json.loads(ECAlgorithm.to_jwk(public)))


@pytest.fixture(scope="module")
def keys() -> PlatformKeys:
    return PlatformKeys.load(make_settings())


@pytest.fixture(scope="module")
def idp_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _dev_verifier(keys: PlatformKeys) -> TokenVerifier:
    return TokenVerifier(make_settings(), keys)


def _oidc_settings(**overrides: Any) -> Settings:
    base = {
        "auth_mode": "oidc",
        "oidc_issuer": OIDC_ISSUER,
        "oidc_audience": OIDC_AUDIENCE,
        "oidc_jwks_url": "https://idp.test/certs",
        "dev_auth_secret": None,
    }
    return make_settings(**(base | overrides))


def _oidc_token(key: Any, algorithm: str = "RS256", **overrides: Any) -> str:
    claims = _claims(**({"iss": OIDC_ISSUER, "aud": OIDC_AUDIENCE, "roles": None} | overrides))
    return jwt.encode(claims, key, algorithm=algorithm)


# --- development sign-in -------------------------------------------------------------


def test_dev_token_yields_a_principal_with_its_roles(keys: PlatformKeys) -> None:
    principal = _dev_verifier(keys).authenticate(_dev_token(), _enabled)

    assert (principal.subject, principal.roles) == ("alice", frozenset({"verifier"}))
    assert principal.delegated_plugin is None


@pytest.mark.parametrize(
    "token",
    [
        _dev_token(exp=int(time.time()) - 10),
        _dev_token(exp=None),
        _dev_token(sub=None),
        _dev_token(sub=""),
        _dev_token(iss="someone-else"),
        jwt.encode(_claims(iss=DEV_ISSUER), "x" * 40, algorithm="HS256"),
        jwt.encode(_claims(iss=DEV_ISSUER), "", algorithm="none"),
        "not-a-token",
        "",
    ],
    ids=[
        "expired",
        "no-exp",
        "no-sub",
        "empty-sub",
        "wrong-issuer",
        "wrong-secret",
        "alg-none",
        "junk",
        "empty",
    ],
)
def test_dev_mode_rejects_invalid_tokens(keys: PlatformKeys, token: str) -> None:
    with pytest.raises(Unauthenticated):
        _dev_verifier(keys).authenticate(token, _enabled)


def test_malformed_roles_claim_grants_no_roles(keys: PlatformKeys) -> None:
    principal = _dev_verifier(keys).authenticate(_dev_token(roles="risk_admin"), _enabled)

    assert principal.roles == frozenset()


def test_dev_mode_rejects_a_dev_issuer_token_signed_with_the_platform_key(
    keys: PlatformKeys,
) -> None:
    token = jwt.encode(_claims(iss=DEV_ISSUER), keys.private_key, algorithm="RS256")

    with pytest.raises(Unauthenticated):
        _dev_verifier(keys).authenticate(token, _enabled)


# --- platform-issued tokens ----------------------------------------------------------


def test_delegated_token_yields_a_delegated_principal(keys: PlatformKeys) -> None:
    token = keys.issue_token("alice", PLUGIN, ["rule_author"], 300).token

    principal = _dev_verifier(keys).authenticate(token, _enabled)

    assert principal.subject == "alice"
    assert principal.roles == frozenset({"rule_author"})
    assert principal.delegated_plugin == PLUGIN


def test_delegated_token_for_a_plugin_that_is_not_enabled_is_rejected(
    keys: PlatformKeys,
) -> None:
    token = keys.issue_token("alice", "disabled-plugin", ["rule_author"], 300).token

    with pytest.raises(Unauthenticated):
        _dev_verifier(keys).authenticate(token, _enabled)


def test_service_token_is_rejected_by_the_api(keys: PlatformKeys) -> None:
    token = keys.issue_token(SERVICE_SUBJECT, PLUGIN, [], 60).token

    with pytest.raises(Unauthenticated):
        _dev_verifier(keys).authenticate(token, _enabled)


def test_expired_platform_token_is_rejected(keys: PlatformKeys) -> None:
    token = keys.issue_token("alice", PLUGIN, ["verifier"], -30).token

    with pytest.raises(Unauthenticated):
        _dev_verifier(keys).authenticate(token, _enabled)


def test_platform_issuer_token_signed_with_the_public_key_as_hmac_secret_is_rejected(
    keys: PlatformKeys,
) -> None:
    claims = _claims(iss=PUBLIC_URL, aud=PLUGIN, roles=["risk_admin"])
    token = _hand_signed_hs256(claims, _public_pem(keys.private_key))

    with pytest.raises(Unauthenticated):
        _dev_verifier(keys).authenticate(token, _enabled)


def test_platform_issuer_token_signed_with_the_dev_secret_is_rejected(
    keys: PlatformKeys,
) -> None:
    claims = _claims(iss=PUBLIC_URL, aud=PLUGIN, roles=["risk_admin"])
    token = jwt.encode(claims, DEV_SECRET, algorithm="HS256")

    with pytest.raises(Unauthenticated):
        _dev_verifier(keys).authenticate(token, _enabled)


def test_platform_issuer_token_signed_with_another_rsa_key_is_rejected(
    keys: PlatformKeys, idp_key: rsa.RSAPrivateKey
) -> None:
    claims = _claims(iss=PUBLIC_URL, aud=PLUGIN, roles=["risk_admin"])
    token = jwt.encode(claims, idp_key, algorithm="RS256")

    with pytest.raises(Unauthenticated):
        _dev_verifier(keys).authenticate(token, _enabled)


def test_platform_issuer_token_is_never_checked_against_the_identity_provider(
    keys: PlatformKeys, idp_key: rsa.RSAPrivateKey
) -> None:
    verifier = TokenVerifier(_oidc_settings(), keys, _Jwks(idp_key))
    claims = _claims(iss=PUBLIC_URL, aud=OIDC_AUDIENCE, roles=["risk_admin"])
    token = jwt.encode(claims, idp_key, algorithm="RS256")

    with pytest.raises(Unauthenticated):
        verifier.authenticate(token, lambda _: True)


# --- OIDC ----------------------------------------------------------------------------


def test_oidc_token_yields_a_principal_with_roles_from_a_dotted_claim(
    keys: PlatformKeys, idp_key: rsa.RSAPrivateKey
) -> None:
    settings = _oidc_settings(oidc_roles_claim="realm_access.roles")
    verifier = TokenVerifier(settings, keys, _Jwks(idp_key))
    token = _oidc_token(idp_key, realm_access={"roles": ["auditor", 7]})

    principal = verifier.authenticate(token, _enabled)

    assert (principal.subject, principal.roles) == ("alice", frozenset({"auditor"}))
    assert principal.delegated_plugin is None


def test_oidc_accepts_es256(keys: PlatformKeys) -> None:
    ec_key = ec.generate_private_key(ec.SECP256R1())
    verifier = TokenVerifier(_oidc_settings(), keys, _Jwks(ec_key))

    principal = verifier.authenticate(_oidc_token(ec_key, "ES256", roles=["integrator"]), _enabled)

    assert principal.roles == frozenset({"integrator"})


def test_oidc_token_without_the_roles_claim_has_no_roles(
    keys: PlatformKeys, idp_key: rsa.RSAPrivateKey
) -> None:
    settings = _oidc_settings(oidc_roles_claim="realm_access.roles")
    verifier = TokenVerifier(settings, keys, _Jwks(idp_key))

    principal = verifier.authenticate(_oidc_token(idp_key, realm_access="none"), _enabled)

    assert principal.roles == frozenset()


@pytest.mark.parametrize(
    "overrides",
    [{"aud": "another-api"}, {"iss": "https://evil.test"}, {"exp": None}, {"aud": None}],
    ids=["wrong-audience", "wrong-issuer", "no-exp", "no-audience"],
)
def test_oidc_rejects_tokens_with_wrong_claims(
    keys: PlatformKeys, idp_key: rsa.RSAPrivateKey, overrides: dict[str, Any]
) -> None:
    verifier = TokenVerifier(_oidc_settings(), keys, _Jwks(idp_key))

    with pytest.raises(Unauthenticated):
        verifier.authenticate(_oidc_token(idp_key, **overrides), _enabled)


def test_oidc_rejects_hs256_signed_with_the_providers_public_key(
    keys: PlatformKeys, idp_key: rsa.RSAPrivateKey
) -> None:
    verifier = TokenVerifier(_oidc_settings(), keys, _Jwks(idp_key))
    claims = _claims(iss=OIDC_ISSUER, aud=OIDC_AUDIENCE)
    token = _hand_signed_hs256(claims, _public_pem(idp_key))

    with pytest.raises(Unauthenticated):
        verifier.authenticate(token, _enabled)


def test_oidc_rejects_a_token_whose_key_the_provider_does_not_publish(
    keys: PlatformKeys, idp_key: rsa.RSAPrivateKey
) -> None:
    verifier = TokenVerifier(_oidc_settings(), keys, _Jwks(None))

    with pytest.raises(Unauthenticated):
        verifier.authenticate(_oidc_token(idp_key), _enabled)


def test_oidc_mode_rejects_development_tokens(
    keys: PlatformKeys, idp_key: rsa.RSAPrivateKey
) -> None:
    verifier = TokenVerifier(_oidc_settings(), keys, _Jwks(idp_key))

    with pytest.raises(Unauthenticated):
        verifier.authenticate(_dev_token(), _enabled)


def test_oidc_verifier_builds_its_own_jwks_client_from_settings(keys: PlatformKeys) -> None:
    verifier = TokenVerifier(_oidc_settings(oidc_jwks_url="http://127.0.0.1:1/certs"), keys)

    with pytest.raises(Unauthenticated):
        verifier.authenticate(_oidc_token(rsa.generate_private_key(65537, 2048)), _enabled)


def test_tokens_minted_when_the_tests_are_imported_outlive_a_slow_run() -> None:
    """Module-level tokens are minted at import; a loaded machine may start the tests minutes
    later, and an expired token would fail every test that uses it with a 401."""
    token = VERIFIER["Authorization"].removeprefix("Bearer ")

    claims = jwt.decode(token, DEV_SECRET, algorithms=[DEV_ALGORITHM], issuer=DEV_ISSUER)

    assert claims["exp"] - claims["iat"] >= 6 * 3600


# --- the office claim ----------------------------------------------------------------


def test_a_token_without_an_office_claim_has_no_office_restriction(keys: PlatformKeys) -> None:
    principal = _dev_verifier(keys).authenticate(_dev_token(), _enabled)

    assert principal.office is None


def test_dev_token_carries_the_office_it_was_minted_with(keys: PlatformKeys) -> None:
    token = issue_dev_token(make_settings(), "alice", ["verifier"], 300, office="NBO")

    principal = _dev_verifier(keys).authenticate(token, _enabled)

    assert principal.office == "NBO"


@pytest.mark.parametrize(
    "office",
    ["", " NBO", "N B O", 7, ["NBO"], {"code": "NBO"}, "x" * 65],
    ids=["empty", "space-first", "inner-spaces", "number", "list", "object", "too-long"],
)
def test_a_malformed_office_claim_refuses_the_token(keys: PlatformKeys, office: object) -> None:
    """Absent means no restriction, so a claim that cannot be read must not be taken as absent."""
    with pytest.raises(Unauthenticated):
        _dev_verifier(keys).authenticate(_dev_token(office=office), _enabled)


def test_oidc_token_yields_its_office_from_a_dotted_claim(
    keys: PlatformKeys, idp_key: rsa.RSAPrivateKey
) -> None:
    settings = _oidc_settings(oidc_office_claim="customs.office")
    verifier = TokenVerifier(settings, keys, _Jwks(idp_key))

    principal = verifier.authenticate(_oidc_token(idp_key, customs={"office": "MSA"}), _enabled)
    unscoped = verifier.authenticate(_oidc_token(idp_key, office="MSA"), _enabled)

    assert (principal.office, unscoped.office) == ("MSA", None)


def test_oidc_token_with_a_malformed_office_claim_is_refused(
    keys: PlatformKeys, idp_key: rsa.RSAPrivateKey
) -> None:
    verifier = TokenVerifier(_oidc_settings(), keys, _Jwks(idp_key))

    with pytest.raises(Unauthenticated):
        verifier.authenticate(_oidc_token(idp_key, office=["MSA", "NBO"]), _enabled)


def test_delegated_token_carries_the_office_of_its_user(keys: PlatformKeys) -> None:
    token = keys.issue_token("alice", PLUGIN, ["verifier"], 300, office="NBO").token
    unscoped = keys.issue_token("bob", PLUGIN, ["verifier"], 300).token

    principal = _dev_verifier(keys).authenticate(token, _enabled)

    assert (principal.office, principal.delegated_plugin) == ("NBO", PLUGIN)
    assert _dev_verifier(keys).authenticate(unscoped, _enabled).office is None
    assert "office" not in jwt.decode(unscoped, options={"verify_signature": False})
