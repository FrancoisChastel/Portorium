"""The platform's signature on a report.

A report's hash is signed with the platform key: the RS256 key the core signs plugin tokens with,
under the same key id (its RFC 7638 thumbprint). The signature is a compact JWS (RFC 7515) with a
small payload:

- protected header: ``{"alg": "RS256", "kid": <key id>, "typ": "vnd.portorium.report+jws"}``;
- payload: ``{"iss": <the core's public URL>, "report_id": <report id>, "report_sha256": <hex>}``
  in canonical JSON (keys sorted, no white space).

Anyone can check it with ``GET /.well-known/report-keys.json``: find the key the header names,
verify the RS256 signature over ``<header>.<payload>`` as base64url, then compare
``report_sha256`` with the SHA-256 of the report's canonical JSON (``docs/report-signatures.md``).

Which keys are trusted is configuration (``auth.report_keys``): a key id it does not know makes
the signature ``unknown_key``, a mismatch; only a key id declared lost is ``key_unavailable``.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any, Literal

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from portorium.auth.keys import SIGNING_ALGORITHM, PlatformKeys
from portorium.canonical import canonical_json

SIGNATURE_TYPE = "vnd.portorium.report+jws"
SignatureCheck = Literal["valid", "invalid", "unknown_key", "key_unavailable"]
_JWS = jwt.PyJWS()
_PAYLOAD_KEYS = {"iss", "report_id", "report_sha256"}


@dataclass(frozen=True, slots=True)
class ReportSignature:
    jws: str
    key_id: str


def sign_report(keys: PlatformKeys, report_id: str, report_sha256: str) -> ReportSignature:
    claims = {"iss": keys.issuer, "report_id": report_id, "report_sha256": report_sha256}
    payload = canonical_json(claims).encode("utf-8")
    headers = {"kid": keys.kid, "typ": SIGNATURE_TYPE}
    jws = _JWS.encode(payload, keys.private_key, algorithm=SIGNING_ALGORITHM, headers=headers)
    return ReportSignature(jws=jws, key_id=keys.kid)


def signed_key_id(jws: str) -> str | None:
    """The key id the signature's header names, or ``None`` when it cannot be read."""
    try:
        header = jwt.get_unverified_header(jws)
    except jwt.DecodeError:
        return None
    kid = header.get("kid")
    return kid if isinstance(kid, str) else None


def _signs(signed: Any, report_id: str, report_sha256: str) -> bool:
    """The payload is a report signature's, for this report and hash. Its issuer is any core:
    a deployment that changes its public URL keeps verifying its earlier reports."""
    return (
        isinstance(signed, dict)
        and set(signed) == _PAYLOAD_KEYS
        and isinstance(signed["iss"], str)
        and bool(signed["iss"])
        and (signed["report_id"], signed["report_sha256"]) == (report_id, report_sha256)
    )


def check_signature(
    jws: str,
    public_keys: Mapping[str, rsa.RSAPublicKey],
    lost: Collection[str],
    report_id: str,
    report_sha256: str,
) -> SignatureCheck:
    """Whether ``jws`` is a trusted key's signature of this report and hash. ``public_keys`` are
    the keys the deployment trusts, by id; ``lost`` the ids of keys it declared lost."""
    kid = signed_key_id(jws)
    if kid is None:
        return "invalid"
    key = public_keys.get(kid)
    if key is None:
        return "key_unavailable" if kid in lost else "unknown_key"
    try:
        decoded = _JWS.decode_complete(jws, key, algorithms=[SIGNING_ALGORITHM])
        signed = json.loads(decoded["payload"])
    except (jwt.InvalidTokenError, ValueError):
        return "invalid"
    if decoded["header"].get("typ") != SIGNATURE_TYPE:
        return "invalid"
    return "valid" if _signs(signed, report_id, report_sha256) else "invalid"
