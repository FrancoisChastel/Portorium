from __future__ import annotations

from typing import Any

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from pydantic import ValidationError

from portorium.settings import Settings, describe_errors, get_settings
from tests.support import DEV_SECRET, make_settings, settings_values

OIDC = {
    "auth_mode": "oidc",
    "oidc_issuer": "https://idp.test/realms/customs",
    "oidc_audience": "portorium",
    "oidc_jwks_url": "https://idp.test/realms/customs/certs",
}


def _pem() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


def _production(**overrides: Any) -> dict[str, Any]:
    base = {
        "env": "production",
        "database_url": "postgresql://portorium@db/portorium",
        "signing_key_pem": _pem(),
        **OIDC,
    }
    return base | overrides


def test_development_defaults_are_accepted_with_dev_auth() -> None:
    settings = make_settings()

    assert settings.auth_mode == "dev"
    assert Settings.model_fields["dev_sign_in"].default is False
    assert settings.sampling_seed_bytes == settings.sampling_seed.get_secret_value().encode()
    assert settings.max_request_bytes == 1_000_000


def test_production_configuration_is_accepted() -> None:
    settings = make_settings(**_production())

    assert settings.env == "production"


@pytest.mark.parametrize(
    ("overrides", "fragment"),
    [
        ({"sampling_seed": "too-short"}, "PORTORIUM_SAMPLING_SEED"),
        ({"dev_auth_secret": None}, "PORTORIUM_DEV_AUTH_SECRET"),
        ({"dev_auth_secret": "short"}, "PORTORIUM_DEV_AUTH_SECRET"),
        ({**OIDC, "oidc_issuer": None}, "PORTORIUM_OIDC_ISSUER"),
        ({**OIDC, "oidc_audience": None}, "PORTORIUM_OIDC_AUDIENCE"),
        ({**OIDC, "oidc_jwks_url": None}, "PORTORIUM_OIDC_JWKS_URL"),
        ({**OIDC, "public_url": OIDC["oidc_issuer"]}, "PORTORIUM_PUBLIC_URL"),
        (_production(database_url="sqlite:///./x.db"), "PORTORIUM_DATABASE_URL"),
        (_production(auth_mode="dev"), "PORTORIUM_AUTH_MODE"),
        (_production(signing_key_pem=None), "PORTORIUM_SIGNING_KEY_PEM"),
        (_production(dev_sign_in=True), "PORTORIUM_DEV_SIGN_IN"),
        ({"oidc_roles_claim": ""}, "PORTORIUM_OIDC_ROLES_CLAIM"),
        ({"max_request_bytes": 0}, "PORTORIUM_MAX_REQUEST_BYTES"),
        ({"plugin_token_ttl_seconds": 0}, "PORTORIUM_PLUGIN_TOKEN_TTL_SECONDS"),
        ({"sampling_seed_id": ""}, "PORTORIUM_SAMPLING_SEED_ID"),
        ({"document_reference_schemes": "HTTPS"}, "PORTORIUM_DOCUMENT_REFERENCE_SCHEMES"),
        ({"document_reference_schemes": "https://"}, "PORTORIUM_DOCUMENT_REFERENCE_SCHEMES"),
        ({"document_reference_schemes": "https,1x"}, "PORTORIUM_DOCUMENT_REFERENCE_SCHEMES"),
        ({"document_reference_schemes": "ht tp"}, "PORTORIUM_DOCUMENT_REFERENCE_SCHEMES"),
        ({"statistics_weighting": "by_value"}, "PORTORIUM_STATISTICS_WEIGHTING"),
        ({"statistics_confidence": 0.79}, "PORTORIUM_STATISTICS_CONFIDENCE"),
        ({"statistics_confidence": 0.995}, "PORTORIUM_STATISTICS_CONFIDENCE"),
        ({"statistics_min_irregularities": 4}, "PORTORIUM_STATISTICS_MIN_IRREGULARITIES"),
        ({"statistics_min_irregularities": 1001}, "PORTORIUM_STATISTICS_MIN_IRREGULARITIES"),
        ({"statistics_min_inspections": 19}, "PORTORIUM_STATISTICS_MIN_INSPECTIONS"),
        ({"statistics_min_inspections": 100_001}, "PORTORIUM_STATISTICS_MIN_INSPECTIONS"),
        (
            {"statistics_min_irregularities": 50, "statistics_min_inspections": 40},
            "PORTORIUM_STATISTICS_MIN_INSPECTIONS",
        ),
    ],
)
def test_invalid_configuration_is_refused_with_a_message_naming_the_setting(
    overrides: dict[str, Any], fragment: str
) -> None:
    with pytest.raises(ValidationError) as raised:
        make_settings(**overrides)

    assert fragment in describe_errors(raised.value)


def test_error_description_never_contains_secret_values() -> None:
    with pytest.raises(ValidationError) as raised:
        make_settings(sampling_seed="too-short", dev_auth_secret=DEV_SECRET)

    described = describe_errors(raised.value)
    assert "too-short" not in described
    assert DEV_SECRET not in described
    assert DEV_SECRET not in str(raised.value)


def test_statistics_default_to_inverse_rate_weights_95_percent_and_10_in_30() -> None:
    defaults = Settings(
        **{
            key: value
            for key, value in settings_values().items()
            if not key.startswith("statistics_")
        }
    )

    assert (
        defaults.statistics_weighting,
        defaults.statistics_confidence,
        defaults.statistics_min_irregularities,
        defaults.statistics_min_inspections,
    ) == ("inverse_rate", 0.95, 10, 30)


def test_public_url_is_normalised_without_a_trailing_slash() -> None:
    assert make_settings(public_url="http://core.test/").public_url == "http://core.test"


@pytest.mark.parametrize(
    "raw",
    ["Plugins.test, ml.internal", '["plugins.test", "ml.internal"]'],
)
def test_allowed_hosts_accept_comma_separated_or_json_text(raw: str) -> None:
    settings = make_settings(plugin_allowed_hosts=raw)

    assert settings.plugin_allowed_hosts == ["plugins.test", "ml.internal"]


def test_document_references_accept_https_and_urn_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("PORTORIUM_DOCUMENT_REFERENCE_SCHEMES", raising=False)
    values = settings_values()
    del values["document_reference_schemes"]

    assert Settings(**values).document_reference_schemes == ["https", "urn"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https, urn, s3", ["https", "urn", "s3"]),
        ('["https", "x-files+v1.2"]', ["https", "x-files+v1.2"]),
        ("", []),
    ],
    ids=["comma-separated", "json", "none"],
)
def test_document_reference_schemes_are_lowercase_scheme_names(
    raw: str, expected: list[str]
) -> None:
    assert make_settings(document_reference_schemes=raw).document_reference_schemes == expected


def test_settings_are_read_from_prefixed_environment_variables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    values = settings_values(plugin_allowed_hosts="a.test,b.test", document_reference_schemes="s3")
    for name, value in values.items():
        if value is not None:
            monkeypatch.setenv(f"PORTORIUM_{name.upper()}", str(value))
    get_settings.cache_clear()

    settings = get_settings()

    assert isinstance(settings, Settings)
    assert settings.plugin_allowed_hosts == ["a.test", "b.test"]
    assert settings.document_reference_schemes == ["s3"]
    assert get_settings() is settings
    get_settings.cache_clear()


def test_missing_required_setting_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PORTORIUM_SAMPLING_SEED", raising=False)
    values = settings_values()
    del values["sampling_seed"]

    with pytest.raises(ValidationError) as raised:
        Settings(**values)

    assert "PORTORIUM_SAMPLING_SEED" in describe_errors(raised.value)
