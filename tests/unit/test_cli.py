from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, inspect, select
from sqlalchemy.orm import Session

from portorium import cli
from portorium.auth.keys import PlatformKeys
from portorium.auth.tokens import TokenVerifier, issue_dev_token
from portorium.db import create_db_engine
from portorium.errors import RoleConflict
from portorium.index.orm import DecisionFact
from portorium.migrate import UpgradeStopped
from portorium.settings import get_settings
from tests.decision_variants import store_policies, variants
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


def test_dev_token_refuses_roles_the_api_would_refuse_with_the_same_message(
    environment: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    settings = make_settings()
    token = issue_dev_token(settings, "flo", ["verifier", "auditor"], 120)
    with pytest.raises(RoleConflict) as refused:
        TokenVerifier(settings, PlatformKeys.load(settings)).authenticate(token, lambda _: False)

    with pytest.raises(SystemExit) as stopped:
        cli.main(["dev-token", "--sub", "flo", "--roles", "verifier, auditor"])

    assert str(stopped.value) == refused.value.message
    assert capsys.readouterr().out == ""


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


def test_db_upgrade_that_a_migration_stops_prints_why_and_fails(
    environment: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def stop(database_url: str) -> None:
        raise UpgradeStopped("Migration 9999 stopped: nothing was changed.")

    monkeypatch.setattr(cli, "upgrade_to_head", stop)

    with pytest.raises(SystemExit) as stopped:
        cli.main(["db", "upgrade"])

    # A message as the exit code: printed to stderr without a traceback, exit status 1.
    assert stopped.value.code == "Migration 9999 stopped: nothing was changed."


def test_db_upgrade_lets_an_unexpected_failure_raise(
    environment: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(database_url: str) -> None:
        raise RuntimeError("not a stop")

    monkeypatch.setattr(cli, "upgrade_to_head", fail)

    with pytest.raises(RuntimeError, match="not a stop"):
        cli.main(["db", "upgrade"])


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


def test_index_backfill_indexes_decisions_stored_without_an_index_once(
    environment: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["db", "upgrade"])
    engine = create_db_engine(environment["values"]["database_url"])
    with Session(engine) as session:
        store_policies(session)
        session.add_all(variants())
        session.commit()
    capsys.readouterr()

    first = cli.main(["index", "backfill"])
    indexed = capsys.readouterr().out
    second = cli.main(["index", "backfill"])
    again = capsys.readouterr().out

    with Session(engine) as session:
        facts = session.execute(select(func.count()).select_from(DecisionFact)).scalar_one()
    engine.dispose()
    assert (first, second) == (0, 0)
    assert indexed == f"Indexed {len(variants())} decision(s).\n"
    assert again == "Indexed 0 decision(s).\n"
    assert facts == len(variants())


def test_dev_token_can_carry_an_office(
    environment: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = cli.main(["dev-token", "--sub", "flo", "--roles", "verifier", "--office", "NBO"])

    token = capsys.readouterr().out.strip()
    settings = make_settings()
    principal = TokenVerifier(settings, PlatformKeys.load(settings)).authenticate(
        token, lambda _: False
    )
    assert exit_code == 0
    assert (principal.subject, principal.office) == ("flo", "NBO")
