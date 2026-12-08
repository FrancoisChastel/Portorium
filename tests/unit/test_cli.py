from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import inspect
from sqlalchemy.orm import Session

from portorium import cli
from portorium.auth.keys import PlatformKeys
from portorium.auth.tokens import TokenVerifier
from portorium.db import create_db_engine
from portorium.settings import get_settings
from tests.decision_variants import index_decisions, variants
from tests.support import make_settings, settings_values


@pytest.fixture
def environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[dict[str, Any]]:
    """Configure the process the way an operator would: through the environment."""
    values = settings_values(
        database_url=f"sqlite:///{tmp_path / 'cli.db'}", plugin_allowed_hosts=""
    )

    def apply(**overrides: Any) -> None:
        for name, value in (values | overrides).items():
            if value is None:
                monkeypatch.delenv(f"PORTORIUM_{name.upper()}", raising=False)
            else:
                monkeypatch.setenv(f"PORTORIUM_{name.upper()}", str(value))
        get_settings.cache_clear()

    apply()
    yield {"values": values, "apply": apply}
    get_settings.cache_clear()


def test_dev_token_prints_a_token_the_api_accepts(
    environment: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = cli.main(
        ["dev-token", "--sub", "alice", "--roles", "risk_admin, auditor", "--ttl", "120"]
    )

    token = capsys.readouterr().out.strip()
    settings = make_settings()
    principal = TokenVerifier(settings, PlatformKeys.load(settings)).authenticate(
        token, lambda _: False
    )
    assert exit_code == 0
    assert (principal.subject, principal.roles) == ("alice", frozenset({"risk_admin", "auditor"}))


def test_dev_token_is_refused_outside_development_sign_in(
    environment: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    environment["apply"](
        auth_mode="oidc",
        oidc_issuer="https://idp.test",
        oidc_audience="portorium",
        oidc_jwks_url="https://idp.test/certs",
    )

    with pytest.raises(SystemExit, match="PORTORIUM_AUTH_MODE=dev"):
        cli.main(["dev-token", "--sub", "alice", "--roles", "risk_admin"])

    assert capsys.readouterr().out == ""


def test_invalid_configuration_stops_with_a_message_naming_the_setting(
    environment: dict[str, Any],
) -> None:
    environment["apply"](sampling_seed="too-short")

    with pytest.raises(SystemExit) as stopped:
        cli.main(["serve"])

    message = str(stopped.value)
    assert message.startswith("Invalid configuration:")
    assert "PORTORIUM_SAMPLING_SEED" in message
    assert "too-short" not in message


def test_unusable_signing_key_stops_the_server_before_it_starts(
    environment: dict[str, Any],
) -> None:
    environment["apply"](signing_key_pem="not a key")

    with pytest.raises(SystemExit, match="PORTORIUM_SIGNING_KEY_PEM"):
        cli.main(["serve"])


def test_db_upgrade_creates_the_schema(environment: dict[str, Any]) -> None:
    exit_code = cli.main(["db", "upgrade"])

    tables = inspect(create_db_engine(environment["values"]["database_url"])).get_table_names()
    assert exit_code == 0
    assert {"rule_versions", "policy_versions", "decisions", "plugins", "audit_log"} <= set(tables)


def test_serve_starts_the_application_on_the_requested_address(
    environment: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    started: dict[str, Any] = {}

    def fake_run(app: Any, **options: Any) -> None:
        started.update(options, title=app.title)

    monkeypatch.setattr("uvicorn.run", fake_run)

    exit_code = cli.main(["serve", "--host", "0.0.0.0", "--port", "9000"])  # noqa: S104

    assert exit_code == 0
    assert (started["title"], started["host"], started["port"]) == ("Portorium", "0.0.0.0", 9000)  # noqa: S104
    assert started["access_log"] is False


def test_index_aggregate_counts_closed_days_once(
    environment: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["db", "upgrade"])
    engine = create_db_engine(environment["values"]["database_url"])
    with Session(engine) as session:
        index_decisions(session, variants(apart=timedelta(hours=7)))
    engine.dispose()

    first = cli.main(["index", "aggregate", "--through", "2026-06-16"])
    counted = capsys.readouterr().out
    second = cli.main(["index", "aggregate", "--through", "2026-06-16"])
    again = capsys.readouterr().out

    assert (first, second) == (0, 0)
    assert counted == "Counted 2 day(s), 2026-06-15 to 2026-06-16.\n"
    assert again == "No day left to count.\n"


def test_index_aggregate_leaves_days_that_are_not_closed_for_later(
    environment: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["db", "upgrade"])
    tomorrow = (datetime.now(UTC) + timedelta(days=1)).date().isoformat()

    exit_code = cli.main(["index", "aggregate", "--through", tomorrow])

    output = capsys.readouterr().out
    assert exit_code == 0
    assert output.startswith("No day left to count.\n")
    assert "are not closed yet and were not counted" in output


def test_index_aggregate_refuses_a_day_that_is_not_a_date(
    environment: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as stopped:
        cli.main(["index", "aggregate", "--through", "yesterday"])

    assert stopped.value.code == 2
    assert "--through" in capsys.readouterr().err
