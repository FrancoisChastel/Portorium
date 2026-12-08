"""The platform's signing key.

The core signs the short-lived tokens it hands to plugins and publishes the
matching public key as a JWKS, so no secret is ever shared with a plugin.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.utils import to_base64url_uint

from portorium.settings import Settings

logger = logging.getLogger(__name__)

SIGNING_ALGORITHM = "RS256"
SERVICE_SUBJECT = "portorium-core"
"""``sub`` of the tokens the core presents to signal providers."""
MIN_KEY_BITS = 2048
_KEY_ERROR = (
    "PORTORIUM_SIGNING_KEY_PEM must be an unencrypted RSA private key of at least "
    f"{MIN_KEY_BITS} bits in PEM format"
)


@dataclass(frozen=True, slots=True)
class IssuedToken:
    token: str
    expires_at: datetime
    jti: str


def _parse_private_key(pem: str) -> rsa.RSAPrivateKey:
    # Environment files often carry the PEM on one line with escaped newlines.
    text = pem.replace("\\n", "\n").strip()
    try:
        key = serialization.load_pem_private_key(text.encode("utf-8"), password=None)
    except (ValueError, TypeError, UnsupportedAlgorithm):
        raise ValueError(_KEY_ERROR) from None
    if not isinstance(key, rsa.RSAPrivateKey) or key.key_size < MIN_KEY_BITS:
        raise ValueError(_KEY_ERROR)
    return key


def _thumbprint(n: str, e: str) -> str:
    """RFC 7638 JWK thumbprint, used as the key id."""
    canonical = json.dumps({"e": e, "kty": "RSA", "n": n}, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(canonical.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


class PlatformKeys:
    def __init__(self, private_key: rsa.RSAPrivateKey, issuer: str) -> None:
        self._private_key = private_key
        self._issuer = issuer
        numbers = private_key.public_key().public_numbers()
        n = to_base64url_uint(numbers.n).decode("ascii")
        e = to_base64url_uint(numbers.e).decode("ascii")
        self._jwk: dict[str, str] = {
            "kty": "RSA",
            "n": n,
            "e": e,
            "alg": SIGNING_ALGORITHM,
            "use": "sig",
            "kid": _thumbprint(n, e),
        }

    @classmethod
    def load(cls, settings: Settings) -> PlatformKeys:
        if settings.signing_key_pem is not None:
            key = _parse_private_key(settings.signing_key_pem.get_secret_value())
            return cls(key, settings.public_url)
        logger.warning(
            "No signing key configured: an ephemeral key was generated. Tokens issued "
            "before a restart will stop verifying. Set PORTORIUM_SIGNING_KEY_PEM."
        )
        key = rsa.generate_private_key(public_exponent=65537, key_size=MIN_KEY_BITS)
        return cls(key, settings.public_url)

    @property
    def private_key(self) -> rsa.RSAPrivateKey:
        return self._private_key

    @property
    def public_key(self) -> rsa.RSAPublicKey:
        return self._private_key.public_key()

    @property
    def issuer(self) -> str:
        return self._issuer

    @property
    def kid(self) -> str:
        return self._jwk["kid"]

    def jwks(self) -> dict[str, list[dict[str, str]]]:
        return {"keys": [dict(self._jwk)]}

    def issue_token(
        self, sub: str, aud: str, roles: Sequence[str], ttl: int, office: str | None = None
    ) -> IssuedToken:
        """Sign a token for one plugin (``aud``), valid for ``ttl`` seconds. A delegated token
        carries the office of its user, if any, so it reaches no more than the user."""
        issued_at = datetime.now(UTC).replace(microsecond=0)
        expires_at = issued_at + timedelta(seconds=ttl)
        jti = str(uuid.uuid4())
        claims: dict[str, Any] = {
            "iss": self._issuer,
            "sub": sub,
            "aud": aud,
            "roles": list(roles),
            "iat": issued_at,
            "exp": expires_at,
            "jti": jti,
        }
        if office is not None:
            claims["office"] = office
        token = jwt.encode(
            claims, self._private_key, algorithm=SIGNING_ALGORITHM, headers={"kid": self.kid}
        )
        return IssuedToken(token=token, expires_at=expires_at, jti=jti)
