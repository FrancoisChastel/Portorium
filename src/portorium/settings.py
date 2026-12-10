"""Runtime configuration, read from ``PORTORIUM_*`` environment variables.

Every combination that would be unsafe to run (development sign-in in
production, a guessable sampling seed, an identity provider that is only half
configured) is refused here, so a misconfigured deployment stops at startup
instead of serving requests.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import (
    Field,
    SecretStr,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from portorium.decisions.sampler import MIN_SEED_BYTES

ENV_PREFIX = "PORTORIUM_"
MIN_DEV_SECRET_CHARS = 32
_URI_SCHEME = re.compile(r"[a-z][a-z0-9+.-]*")
"""A URI scheme name (RFC 3986), in the lowercase form a parsed URI reports."""


def _env(field: str) -> str:
    return f"{ENV_PREFIX}{field.upper()}"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix=ENV_PREFIX, extra="ignore", frozen=True)

    env: Literal["development", "production"] = "development"
    database_url: str = "sqlite:///./portorium.db"
    auth_mode: Literal["oidc", "dev"] = "oidc"
    oidc_issuer: str | None = None
    oidc_audience: str | None = None
    oidc_jwks_url: str | None = None
    oidc_roles_claim: str = Field(default="roles", min_length=1)
    oidc_office_claim: str = Field(default="office", min_length=1)
    dev_auth_secret: SecretStr | None = None
    sampling_seed: SecretStr
    sampling_seed_id: str = Field(min_length=1, max_length=64)
    signing_key_pem: SecretStr | None = None
    report_retired_keys: str | None = None
    """Retired keys that still check the reports they signed: a JWKS document, inline JSON or the
    path of a file holding it, each key with its ``retired_at``."""
    report_lost_key_ids: Annotated[list[str], NoDecode] = Field(default_factory=list)
    """Key ids whose public key is gone: their reports verify as ``key_unavailable``."""
    public_url: str = "http://localhost:8000"
    plugin_allowed_hosts: Annotated[list[str], NoDecode] = Field(default_factory=list)
    plugin_token_ttl_seconds: int = Field(default=900, ge=1, le=86_400)
    max_request_bytes: int = Field(default=1_000_000, ge=1)
    console_dir: Path | None = None
    """The built web console, served under ``/console/``. Unset: no console is served."""
    dev_sign_in: bool = False
    """Offer ``POST /v1/dev/sign-in``: a token for any role, without a password. Development
    only; it also needs ``env=development`` and ``auth_mode=dev``. ``scripts/dev.sh`` sets it."""
    suggest_per_minute: int = Field(default=20, ge=1, le=10_000)
    """Suggestions an officer may ask for in any minute, counted in each process."""
    document_reference_schemes: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["https", "urn"]
    )
    statistics_weighting: Literal["inverse_rate", "unweighted"] = "inverse_rate"
    """How random checks are weighted across segments; see ``docs/statistics.md``."""
    statistics_confidence: float = Field(default=0.95, ge=0.80, le=0.99)
    statistics_min_irregularities: int = Field(default=10, ge=5, le=1000)
    """The fewest irregularities a cell needs for a figure to be shown. No request lowers it."""
    statistics_min_inspections: int = Field(default=30, ge=20, le=100_000)
    """The fewest inspections a cell needs, at least as many as the irregularities."""

    @field_validator(
        "plugin_allowed_hosts", "document_reference_schemes", "report_lost_key_ids", mode="before"
    )
    @classmethod
    def _parse_list(cls, value: object) -> object:
        """Accept ``a.example,b.example`` as well as a JSON list in the environment."""
        if not isinstance(value, str):
            return value
        text = value.strip()
        if text.startswith("["):
            return json.loads(text)
        return [item for part in text.split(",") if (item := part.strip())]

    @field_validator("plugin_allowed_hosts")
    @classmethod
    def _lowercase_hosts(cls, value: list[str]) -> list[str]:
        return [host.lower() for host in value]

    @field_validator("console_dir")
    @classmethod
    def _console_is_built(cls, value: Path | None) -> Path | None:
        if value is not None and not (value / "index.html").is_file():
            raise ValueError("must be a directory holding the built console, with its index.html")
        return value

    @field_validator("document_reference_schemes")
    @classmethod
    def _scheme_names(cls, value: list[str]) -> list[str]:
        if not all(_URI_SCHEME.fullmatch(scheme) for scheme in value):
            raise ValueError("must list lowercase URI scheme names, for example https,urn")
        return value

    @field_validator("statistics_min_inspections")
    @classmethod
    def _inspections_cover_irregularities(cls, value: int, info: ValidationInfo) -> int:
        irregularities = info.data.get("statistics_min_irregularities")
        if irregularities is not None and value < irregularities:
            raise ValueError("must be at least PORTORIUM_STATISTICS_MIN_IRREGULARITIES")
        return value

    @field_validator("public_url")
    @classmethod
    def _strip_trailing_slash(cls, value: str) -> str:
        return value.rstrip("/")

    @model_validator(mode="after")
    def _is_safe_to_run(self) -> Settings:
        problems = [*self._seed_problems(), *self._auth_problems(), *self._production_problems()]
        if problems:
            raise ValueError("; ".join(problems))
        return self

    def _seed_problems(self) -> list[str]:
        if len(self.sampling_seed_bytes) < MIN_SEED_BYTES:
            return [f"{_env('sampling_seed')} must be at least {MIN_SEED_BYTES} bytes"]
        return []

    def _auth_problems(self) -> list[str]:
        if self.auth_mode == "dev":
            secret = self.dev_auth_secret
            if secret is None or len(secret.get_secret_value()) < MIN_DEV_SECRET_CHARS:
                return [
                    f"{_env('dev_auth_secret')} must be at least {MIN_DEV_SECRET_CHARS} "
                    f"characters when {_env('auth_mode')}=dev"
                ]
            return []
        problems = [
            f"{_env(name)} is required when {_env('auth_mode')}=oidc"
            for name in ("oidc_issuer", "oidc_audience", "oidc_jwks_url")
            if not getattr(self, name)
        ]
        if self.oidc_issuer is not None and self.oidc_issuer.rstrip("/") == self.public_url:
            problems.append(
                f"{_env('public_url')} must differ from {_env('oidc_issuer')}: the issuer "
                "tells platform-signed tokens apart from the identity provider's"
            )
        return problems

    def _production_problems(self) -> list[str]:
        if self.env != "production":
            return []
        problems = []
        if not self.database_url.startswith("postgresql"):
            problems.append(f"{_env('database_url')} must be a postgresql URL in production")
        if self.auth_mode == "dev":
            problems.append(f"{_env('auth_mode')}=dev is not allowed in production")
        if self.signing_key_pem is None:
            problems.append(f"{_env('signing_key_pem')} is required in production")
        if self.dev_sign_in:
            problems.append(f"{_env('dev_sign_in')} is not allowed in production")
        return problems

    @property
    def offers_dev_sign_in(self) -> bool:
        """Development sign-in is offered only when asked for, in development, with dev tokens."""
        return self.dev_sign_in and self.env == "development" and self.auth_mode == "dev"

    @property
    def sampling_seed_bytes(self) -> bytes:
        return self.sampling_seed.get_secret_value().encode("utf-8")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def describe_errors(error: ValidationError) -> str:
    """One line per problem, naming the environment variable and never its value."""
    lines = []
    for item in error.errors(include_input=False, include_url=False, include_context=False):
        message = str(item["msg"]).removeprefix("Value error, ")
        location = item["loc"]
        lines.append(f"{_env(str(location[0]))}: {message}" if location else message)
    return "\n".join(lines)
