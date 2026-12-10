"""The keys a signed report can be checked with.

The trust anchor is configuration, never a table: whoever owns the tables can rewrite a report and
sign it with a key of their own, so a key is trusted only when the deployment says so.

- **Current.** The platform key (``PORTORIUM_SIGNING_KEY_PEM``), which signs new reports.
- **Retired.** ``PORTORIUM_REPORT_RETIRED_KEYS``: a JWKS document, inline JSON or the path of a
  file holding it, listing the public keys that signed earlier reports, each with its
  ``retired_at``. Each ``kid`` must be the key's RFC 7638 thumbprint, recomputed here.
- **Lost.** ``PORTORIUM_REPORT_LOST_KEY_IDS``: key ids whose public key is gone. Their reports
  answer ``key_unavailable``; any other key id is a mismatch.

Retired keys are published at ``/.well-known/report-keys.json``, never in the token JWKS: JOSE
libraries ignore a retirement mark, so plugins would keep accepting tokens signed with them.
A key set that cannot be trusted stops the service at startup.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.utils import base64url_decode, to_base64url_uint
from pydantic import AwareDatetime, BaseModel, ConfigDict, ValidationError

from portorium.auth.keys import MIN_KEY_BITS, PlatformKeys, thumbprint
from portorium.settings import Settings

RETIRED = "PORTORIUM_REPORT_RETIRED_KEYS"
LOST = "PORTORIUM_REPORT_LOST_KEY_IDS"


@dataclass(frozen=True, slots=True)
class VerificationKey:
    kid: str
    public_key: rsa.RSAPublicKey
    jwk: dict[str, str]
    """The public JWK: ``kty``, ``n``, ``e``, ``alg``, ``use`` and ``kid``."""
    retired_at: datetime | None


@dataclass(frozen=True, slots=True)
class ReportKeys:
    current: VerificationKey
    retired: tuple[VerificationKey, ...]
    lost: frozenset[str]

    def public_keys(self) -> dict[str, rsa.RSAPublicKey]:
        return {key.kid: key.public_key for key in (self.current, *self.retired)}

    def document(self) -> dict[str, list[dict[str, Any]]]:
        """What ``/.well-known/report-keys.json`` publishes."""
        keys = (self.current, *self.retired)
        return {
            "keys": [
                key.jwk
                | {"retired_at": None if key.retired_at is None else key.retired_at.isoformat()}
                for key in keys
            ]
        }


class _RetiredKey(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    kty: Literal["RSA"]
    n: str
    e: str
    kid: str
    alg: Literal["RS256"] = "RS256"
    use: Literal["sig"] = "sig"
    retired_at: AwareDatetime


class _RetiredSet(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    keys: list[_RetiredKey]


def _refused(message: str) -> ValueError:
    return ValueError(f"{RETIRED}: {message}")


def _text(value: str) -> str:
    """The JWKS document: inline JSON, or the content of the file at that path."""
    text = value.strip()
    if text.startswith("{"):
        return text
    try:
        return Path(text).read_text(encoding="utf-8")
    except OSError:
        raise _refused("the file cannot be read") from None


def _parsed(value: str) -> _RetiredSet:
    try:
        return _RetiredSet.model_validate(json.loads(_text(value)))
    except json.JSONDecodeError:
        raise _refused("is not JSON") from None
    except ValidationError as problem:
        where = ", ".join(".".join(map(str, item["loc"])) for item in problem.errors())
        raise _refused(
            f"is not a key set of RSA keys with a kid and retired_at ({where})"
        ) from None


def _key(entry: _RetiredKey) -> VerificationKey:
    try:
        numbers = rsa.RSAPublicNumbers(
            int.from_bytes(base64url_decode(entry.e), "big"),
            int.from_bytes(base64url_decode(entry.n), "big"),
        )
        public_key = numbers.public_key()
    except (ValueError, TypeError):
        raise _refused(f"key {entry.kid} is not an RSA public key") from None
    if public_key.key_size < MIN_KEY_BITS:
        raise _refused(f"key {entry.kid} has fewer than {MIN_KEY_BITS} bits")
    n = to_base64url_uint(numbers.n).decode("ascii")
    e = to_base64url_uint(numbers.e).decode("ascii")
    if thumbprint(n, e) != entry.kid:
        raise _refused(f"key {entry.kid} is not named by its RFC 7638 thumbprint")
    jwk = {"kty": "RSA", "n": n, "e": e, "alg": entry.alg, "use": entry.use, "kid": entry.kid}
    return VerificationKey(entry.kid, public_key, jwk, entry.retired_at)


def _retired(value: str | None, current: str) -> Iterator[VerificationKey]:
    if not value:
        return
    seen = {current}
    for entry in _parsed(value).keys:
        key = _key(entry)
        if key.kid == current:
            raise _refused(f"key {key.kid} is the current key; it is not retired")
        if key.kid in seen:
            raise _refused(f"key {key.kid} is listed twice")
        seen.add(key.kid)
        yield key


def load_report_keys(settings: Settings, platform: PlatformKeys) -> ReportKeys:
    """The keys reports are checked with. Raises ``ValueError`` naming the setting at fault."""
    (jwk,) = platform.jwks()["keys"]
    current = VerificationKey(platform.kid, platform.public_key, jwk, None)
    retired = tuple(_retired(settings.report_retired_keys, platform.kid))
    lost = frozenset(settings.report_lost_key_ids)
    published = {current.kid, *(key.kid for key in retired)}
    if lost & published:
        raise ValueError(
            f"{LOST}: a published key cannot be lost: {', '.join(sorted(lost & published))}"
        )
    return ReportKeys(current, retired, lost)
