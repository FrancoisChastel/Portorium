"""The platform's signature on a report.

A report's hash is signed with the platform key: the RS256 key the core signs plugin tokens with,
whose public half is published at ``GET /.well-known/jwks.json`` under the same key id (its RFC
7638 thumbprint). The signature is a compact JWS (RFC 7515) with a small payload:

- protected header: ``{"alg": "RS256", "kid": <key id>, "typ": "portorium-report+jws"}``;
- payload: ``{"report_id": <report id>, "report_sha256": <hex SHA-256 of the report>}`` in
  canonical JSON (keys sorted, no white space).

Anyone with the JWKS can check it: find the key whose ``kid`` the header names, verify the RS256
signature over ``<header>.<payload>`` as base64url, then compare ``report_sha256`` with the SHA-256
of the report's canonical JSON. See ``docs/reports.md``.

A key that is no longer published cannot say anything about a signature: that is
``key_unavailable``, never ``invalid``.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from portorium.auth.keys import SIGNING_ALGORITHM, PlatformKeys
from portorium.canonical import canonical_json

SIGNATURE_TYPE = "portorium-report+jws"
SignatureCheck = Literal["valid", "invalid", "key_unavailable"]
_JWS = jwt.PyJWS()


@dataclass(frozen=True, slots=True)
class ReportSignature:
    jws: str
    key_id: str


def _payload(report_id: str, report_sha256: str) -> dict[str, Any]:
    return {"report_id": report_id, "report_sha256": report_sha256}


def sign_report(keys: PlatformKeys, report_id: str, report_sha256: str) -> ReportSignature:
    payload = canonical_json(_payload(report_id, report_sha256)).encode("utf-8")
    headers = {"kid": keys.kid, "typ": SIGNATURE_TYPE}
    jws = _JWS.encode(payload, keys.private_key, algorithm=SIGNING_ALGORITHM, headers=headers)
    return ReportSignature(jws=jws, key_id=keys.kid)


def published_keys(keys: PlatformKeys) -> dict[str, rsa.RSAPublicKey]:
    """The public keys a signature can be checked with today, by key id."""
    return {keys.kid: keys.public_key}


def signed_key_id(jws: str) -> str | None:
    """The key id the signature's header names, or ``None`` when it cannot be read."""
    try:
        header = jwt.get_unverified_header(jws)
    except jwt.DecodeError:
        return None
    kid = header.get("kid")
    return kid if isinstance(kid, str) else None


def check_signature(
    jws: str,
    public_keys: Mapping[str, rsa.RSAPublicKey],
    report_id: str,
    report_sha256: str,
) -> SignatureCheck:
    """Whether ``jws`` is the platform's signature of this report and hash."""
    kid = signed_key_id(jws)
    if kid is None:
        return "invalid"
    key = public_keys.get(kid)
    if key is None:
        return "key_unavailable"
    try:
        decoded = _JWS.decode_complete(jws, key, algorithms=[SIGNING_ALGORITHM])
        signed = json.loads(decoded["payload"])
    except (jwt.InvalidTokenError, ValueError):
        return "invalid"
    if decoded["header"].get("typ") != SIGNATURE_TYPE:
        return "invalid"
    return "valid" if signed == _payload(report_id, report_sha256) else "invalid"
