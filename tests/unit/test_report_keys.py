"""The keys a report's signature is checked with come from configuration, never from a table.

The current platform key, the retired keys the operator lists in
``PORTORIUM_REPORT_RETIRED_KEYS`` (a JWKS document, inline or in a file, each key with its
``retired_at``), and the key ids ``PORTORIUM_REPORT_LOST_KEY_IDS`` declares lost. Each retired
key's ``kid`` must be its RFC 7638 thumbprint, recomputed at load.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from portorium.auth.keys import PlatformKeys
from portorium.auth.report_keys import load_report_keys
from tests.support import make_settings

CURRENT = PlatformKeys.load(make_settings())
OLD = PlatformKeys.load(make_settings(signing_key_pem=None))
RETIRED_AT = "2026-11-30T12:00:00+00:00"


def retired(*keys: PlatformKeys, **overrides: Any) -> str:
    """A JWKS document listing ``keys`` as retired."""
    entries = [key.jwks()["keys"][0] | {"retired_at": RETIRED_AT} | overrides for key in keys]
    return json.dumps({"keys": entries})


def test_without_configuration_only_the_current_key_checks_reports() -> None:
    keys = load_report_keys(make_settings(), CURRENT)

    assert set(keys.public_keys()) == {CURRENT.kid}
    assert keys.lost == frozenset()


def test_retired_keys_are_read_inline_or_from_a_file(tmp_path: Path) -> None:
    path = tmp_path / "retired.json"
    path.write_text(retired(OLD), encoding="utf-8")

    inline = load_report_keys(make_settings(report_retired_keys=retired(OLD)), CURRENT)
    from_file = load_report_keys(make_settings(report_retired_keys=str(path)), CURRENT)

    assert set(inline.public_keys()) == set(from_file.public_keys()) == {CURRENT.kid, OLD.kid}


def test_the_published_document_dates_retired_keys_and_holds_no_private_part() -> None:
    keys = load_report_keys(make_settings(report_retired_keys=retired(OLD)), CURRENT)

    current, old = keys.document()["keys"]

    assert (current["kid"], current["retired_at"]) == (CURRENT.kid, None)
    assert (old["kid"], old["retired_at"]) == (OLD.kid, RETIRED_AT)
    for key in (current, old):
        assert set(key) == {"kty", "n", "e", "alg", "use", "kid", "retired_at"}


def test_lost_key_ids_are_read_as_a_list() -> None:
    keys = load_report_keys(make_settings(report_lost_key_ids="key-a, key-b"), CURRENT)

    assert keys.lost == frozenset({"key-a", "key-b"})


def _small_key() -> str:
    small = rsa.generate_private_key(public_exponent=65537, key_size=1024)  # noqa: S505
    numbers = small.public_key().public_numbers()
    from jwt.utils import to_base64url_uint

    from portorium.auth.keys import thumbprint

    n = to_base64url_uint(numbers.n).decode()
    e = to_base64url_uint(numbers.e).decode()
    entry = {"kty": "RSA", "n": n, "e": e, "kid": thumbprint(n, e), "retired_at": RETIRED_AT}
    return json.dumps({"keys": [entry]})


@pytest.mark.parametrize(
    ("configured", "message"),
    [
        (lambda: retired(OLD, kid="an-old-key"), "thumbprint"),
        (lambda: retired(OLD, retired_at=None), "retired_at"),
        (lambda: retired(OLD, retired_at="2026-11-30T12:00:00"), "retired_at"),
        (lambda: retired(OLD, kty="EC"), "kty"),
        (lambda: retired(OLD, OLD), "twice"),
        (lambda: retired(CURRENT), "current key"),
        (lambda: "{not json", "JSON"),
        (lambda: '{"keys": "none"}', "keys"),
        (lambda: "/no/such/file.json", "cannot be read"),
        (_small_key, "2048"),
    ],
    ids=[
        "kid-is-not-its-thumbprint",
        "not-dated",
        "dated-without-a-zone",
        "not-rsa",
        "listed-twice",
        "the-current-key",
        "not-json",
        "not-a-key-set",
        "no-such-file",
        "too-small",
    ],
)
def test_a_retired_key_set_that_cannot_be_trusted_stops_startup(
    configured: Any, message: str
) -> None:
    with pytest.raises(ValueError, match="PORTORIUM_REPORT_RETIRED_KEYS") as raised:
        load_report_keys(make_settings(report_retired_keys=configured()), CURRENT)

    assert message in str(raised.value)


@pytest.mark.parametrize("lost", ["CURRENT", "OLD"], ids=["the-current-key", "a-retired-key"])
def test_a_key_id_cannot_be_both_published_and_lost(lost: str) -> None:
    kid = {"CURRENT": CURRENT.kid, "OLD": OLD.kid}[lost]
    settings = make_settings(report_retired_keys=retired(OLD), report_lost_key_ids=kid)

    with pytest.raises(ValueError, match="PORTORIUM_REPORT_LOST_KEY_IDS"):
        load_report_keys(settings, CURRENT)
