"""Run the Alembic migrations from code, for the CLI and the tests."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config

_DIRECTORY = "migrations"


class UpgradeStopped(RuntimeError):
    """A migration refused to go on, and nothing was changed: the upgrade runs in one transaction.

    The message is written for the operator, who acts on it and runs the upgrade again.
    """


def _script_location() -> Path:
    """The migrations ship next to the source tree, not inside the package."""
    candidates = [Path.cwd() / _DIRECTORY, Path(__file__).resolve().parents[2] / _DIRECTORY]
    for candidate in candidates:
        if (candidate / "env.py").is_file():
            return candidate
    raise FileNotFoundError(
        f"No '{_DIRECTORY}' directory found. Run this from the repository root."
    )


def alembic_config(database_url: str) -> Config:
    config = Config()
    config.set_main_option("script_location", str(_script_location()).replace("%", "%%"))
    # Passed as an attribute, not an option: a URL may contain '%', which
    # configparser would try to interpolate.
    config.attributes["database_url"] = database_url
    return config


def upgrade_to_head(database_url: str) -> None:
    command.upgrade(alembic_config(database_url), "head")
