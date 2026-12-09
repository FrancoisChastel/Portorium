"""Bearer token verification.

A token can come from three sources, and each is verified with its own key
and its own pinned algorithms. The unverified ``iss`` claim only chooses
*which* check runs; it never chooses the key or the algorithm within a check.
A token that claims the platform as issuer is therefore only ever verified
with the platform's RSA public key and RS256, which rules out presenting an
HMAC token "signed" with a public key.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

import jwt
from pydantic import TypeAdapter, ValidationError

from portorium.auth.jwks import ThrottledJwks
from portorium.auth.keys import SERVICE_SUBJECT, SIGNING_ALGORITHM, PlatformKeys
from portorium.auth.permissions import (
    Permission,
    conflicting_permissions,
    conflicting_roles,
    permissions_for,
)
from portorium.auth.principal import Principal
from portorium.declarations.models import Identifier
from portorium.errors import RoleConflict, Unauthenticated
from portorium.settings import Settings

logger = logging.getLogger(__name__)

DEV_ISSUER = "portorium-dev"
DEV_ALGORITHM = "HS256"
OIDC_ALGORITHMS = ("RS256", "ES256")
_JWKS_TIMEOUT_SECONDS = 5
MAX_SUBJECT_LENGTH = 256
"""Width of the columns that record who did what."""

PluginLookup = Callable[[str], bool]
"""Tells whether a plugin id may be the audience of a delegated token."""


class SigningKeySource(Protocol):
    def get_signing_key_from_jwt(self, token: str | bytes) -> jwt.PyJWK: ...


def _string_list(value: object) -> frozenset[str]:
    if not isinstance(value, list):
        return frozenset()
    return frozenset(item for item in value if isinstance(item, str))


def _claim_at(claims: dict[str, Any], dotted_path: str) -> object:
    current: object = claims
    for part in dotted_path.split("."):
        if not isinstance(current, dict):
            return None
        current = current.get(part)
    return current


_OFFICE = TypeAdapter(Identifier)
OFFICE_CLAIM = "office"
"""The claim a development or platform-issued token carries its office in."""


def _office(value: object) -> str | None:
    """The office a token is scoped to. Absent means no restriction, so a claim that is present
    but cannot be read refuses the token rather than lifting the restriction."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise Unauthenticated()
    try:
        return _OFFICE.validate_python(value)
    except ValidationError:
        raise Unauthenticated() from None


def _subject(claims: dict[str, Any]) -> str:
    """The identity separation of duties compares; it must fit where it is stored."""
    subject = claims.get("sub")
    if not isinstance(subject, str) or not 0 < len(subject) <= MAX_SUBJECT_LENGTH:
        raise Unauthenticated()
    return subject


def _refuse_conflicting_roles(principal: Principal) -> None:
    """Refuse a caller whose roles may not be held together (ADR 0013), whatever issued the
    token. No role is dropped instead: an operator has to split the account, and would not
    notice a role quietly ignored."""
    roles = sorted(conflicting_roles(principal.roles))
    if not roles:
        return
    held = conflicting_permissions(permissions_for(principal.roles))
    permissions = sorted(permission.value for permission in held)
    logger.warning(
        "role_conflict",
        extra={
            "subject": principal.subject,
            "roles": roles,
            "permissions": permissions,
            "delegated_plugin": principal.delegated_plugin,
        },
    )
    revealing = ", ".join(sorted(held - {Permission.DECISIONS_INSTRUCT}))
    raise RoleConflict(
        f"This account holds {Permission.DECISIONS_INSTRUCT.value} together with {revealing}, "
        "which officers may not hold: they would tell the random checks apart. Ask an "
        "administrator to give these roles to separate accounts.",
        details={"roles": roles, "permissions": permissions},
    )


class _DevCheck:
    """Development sign-in: HS256 with the shared secret."""

    def __init__(self, secret: str) -> None:
        self._secret = secret

    def __call__(self, token: str) -> Principal:
        claims = jwt.decode(
            token,
            self._secret,
            algorithms=[DEV_ALGORITHM],
            issuer=DEV_ISSUER,
            options={"require": ["exp", "iss", "sub"]},
        )
        return Principal(
            _subject(claims),
            _string_list(claims.get("roles")),
            office=_office(claims.get(OFFICE_CLAIM)),
        )


class _OidcCheck:
    """The administration's identity provider: RS256 or ES256 against its JWKS."""

    def __init__(
        self, issuer: str, audience: str, claims: tuple[str, str], keys: SigningKeySource
    ) -> None:
        self._issuer = issuer
        self._audience = audience
        self._roles_claim, self._office_claim = claims
        self._keys = keys

    def __call__(self, token: str) -> Principal:
        # Checked on the unverified header so that a token which could never be
        # accepted does not cost a key lookup, let alone a call to the provider.
        if jwt.get_unverified_header(token).get("alg") not in OIDC_ALGORITHMS:
            raise Unauthenticated()
        signing_key = self._keys.get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            signing_key.key,
            algorithms=list(OIDC_ALGORITHMS),
            issuer=self._issuer,
            audience=self._audience,
            options={"require": ["exp", "iss", "aud", "sub"]},
        )
        return Principal(
            _subject(claims),
            _string_list(_claim_at(claims, self._roles_claim)),
            office=_office(_claim_at(claims, self._office_claim)),
        )


def _user_check(
    settings: Settings, jwks_client: SigningKeySource | None
) -> Callable[[str], Principal]:
    """The check for tokens the platform did not issue, fixed once at startup.

    ``Settings`` already refuses an incomplete sign-in configuration; refusing
    it again here means a verifier can never exist that would skip the
    issuer or audience check.
    """
    if settings.auth_mode == "dev":
        if settings.dev_auth_secret is None:
            raise ValueError("PORTORIUM_DEV_AUTH_SECRET is required when PORTORIUM_AUTH_MODE=dev")
        return _DevCheck(settings.dev_auth_secret.get_secret_value())
    if not settings.oidc_issuer:
        raise ValueError("PORTORIUM_OIDC_ISSUER is required when PORTORIUM_AUTH_MODE=oidc")
    if not settings.oidc_audience:
        raise ValueError("PORTORIUM_OIDC_AUDIENCE is required when PORTORIUM_AUTH_MODE=oidc")
    if jwks_client is None:
        if not settings.oidc_jwks_url:
            raise ValueError("PORTORIUM_OIDC_JWKS_URL is required when PORTORIUM_AUTH_MODE=oidc")
        provider = jwt.PyJWKClient(settings.oidc_jwks_url, timeout=_JWKS_TIMEOUT_SECONDS)
        jwks_client = ThrottledJwks(provider)
    claims = (settings.oidc_roles_claim, settings.oidc_office_claim)
    return _OidcCheck(settings.oidc_issuer, settings.oidc_audience, claims, jwks_client)


class TokenVerifier:
    def __init__(
        self,
        settings: Settings,
        keys: PlatformKeys,
        jwks_client: SigningKeySource | None = None,
    ) -> None:
        self._keys = keys
        self._user_check = _user_check(settings, jwks_client)

    def authenticate(self, token: str, is_enabled_plugin: PluginLookup) -> Principal:
        """Return the caller. Raise ``Unauthenticated`` when the token cannot be accepted,
        whatever the reason, and ``RoleConflict`` when it can but its roles may not be held
        together, which is said only of a token that verifies."""
        try:
            principal = self._verified(token, is_enabled_plugin)
        except jwt.PyJWTError as error:
            logger.info("token_rejected", extra={"reason": type(error).__name__})
            raise Unauthenticated() from None
        _refuse_conflicting_roles(principal)
        return principal

    def _verified(self, token: str, is_enabled_plugin: PluginLookup) -> Principal:
        issuer = jwt.decode(token, options={"verify_signature": False}).get("iss")
        if issuer == self._keys.issuer:
            return self._platform_issued(token, is_enabled_plugin)
        return self._user_check(token)

    def _platform_issued(self, token: str, is_enabled_plugin: PluginLookup) -> Principal:
        claims = jwt.decode(
            token,
            self._keys.public_key,
            algorithms=[SIGNING_ALGORITHM],
            issuer=self._keys.issuer,
            options={"require": ["exp", "iat", "sub", "aud"], "verify_aud": False},
        )
        audience = claims["aud"]
        if not isinstance(audience, str) or not is_enabled_plugin(audience):
            raise Unauthenticated()
        subject = _subject(claims)
        if subject == SERVICE_SUBJECT:
            # Service tokens identify the core to a plugin; they open nothing here.
            raise Unauthenticated()
        return Principal(
            subject,
            _string_list(claims.get("roles")),
            delegated_plugin=audience,
            office=_office(claims.get(OFFICE_CLAIM)),
        )


def issue_dev_token(
    settings: Settings,
    subject: str,
    roles: Sequence[str],
    ttl: int,
    office: str | None = None,
) -> str:
    """Sign a development token, scoped to ``office`` when given. Refused unless development
    sign-in is configured."""
    secret = settings.dev_auth_secret
    if settings.auth_mode != "dev" or secret is None:
        raise ValueError("Development tokens are only available when PORTORIUM_AUTH_MODE=dev")
    issued_at = datetime.now(UTC)
    claims = {
        "iss": DEV_ISSUER,
        "sub": subject,
        "roles": list(roles),
        "iat": issued_at,
        "exp": issued_at + timedelta(seconds=ttl),
    }
    if office is not None:
        claims[OFFICE_CLAIM] = office
    return jwt.encode(claims, secret.get_secret_value(), algorithm=DEV_ALGORITHM)
