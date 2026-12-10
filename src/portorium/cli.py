"""Command line entry point: ``portorium serve | db upgrade | dev-token | index backfill``."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

import uvicorn
from pydantic import ValidationError
from sqlalchemy.orm import Session

from portorium.auth.principal import Principal
from portorium.auth.tokens import issue_dev_token, refuse_conflicting_roles
from portorium.db import create_db_engine
from portorium.errors import RoleConflict
from portorium.index.service import backfill_missing
from portorium.logging_config import configure_logging
from portorium.main import create_app
from portorium.migrate import UpgradeStopped, upgrade_to_head
from portorium.settings import Settings, describe_errors, get_settings


def _load_settings() -> Settings:
    try:
        return get_settings()
    except ValidationError as error:
        raise SystemExit(f"Invalid configuration:\n{describe_errors(error)}") from None


def _serve(args: argparse.Namespace) -> int:
    settings = _load_settings()
    configure_logging()
    try:
        app = create_app(settings)
    except ValueError as error:
        # Raised with a message written for the operator, e.g. an unusable signing key.
        raise SystemExit(f"Invalid configuration:\n{error}") from None
    # Logging is already configured; requests are logged by the application itself.
    uvicorn.run(app, host=args.host, port=args.port, log_config=None, access_log=False)
    return 0


def _db_upgrade(args: argparse.Namespace) -> int:
    settings = _load_settings()
    configure_logging()
    try:
        upgrade_to_head(settings.database_url)
    except UpgradeStopped as stopped:
        # Written for the operator, who needs what to do, not a traceback.
        raise SystemExit(str(stopped)) from None
    return 0


def _dev_token(args: argparse.Namespace) -> int:
    settings = _load_settings()
    roles = [role for part in args.roles.split(",") if (role := part.strip())]
    try:
        # A token the API would refuse on every route is not minted.
        refuse_conflicting_roles(Principal(args.sub, frozenset(roles)))
        token = issue_dev_token(settings, args.sub, roles, args.ttl, office=args.office)
    except RoleConflict as refusal:
        raise SystemExit(refusal.message) from None
    except ValueError as error:
        raise SystemExit(str(error)) from None
    sys.stdout.write(token + "\n")
    return 0


def _index_backfill(args: argparse.Namespace) -> int:
    settings = _load_settings()
    configure_logging()
    engine = create_db_engine(settings.database_url)
    try:
        with Session(engine) as session:
            indexed = backfill_missing(session)
    finally:
        engine.dispose()
    sys.stdout.write(f"Indexed {indexed} decision(s).\n")
    return 0


_BACKFILL_HELP = """\
Write the decision index of every stored decision that has none, oldest first, in batches.
Migration 0004 indexes the decisions stored before it; this repairs any decision that a
version older than 0004 wrote during or after the upgrade. Decisions already indexed are left
as they are, so the command is safe to run again. Run one at a time."""


def _add_index_commands(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    index = commands.add_parser("index", help="decision index maintenance")
    index_commands = index.add_subparsers(dest="index_command", required=True)
    backfill = index_commands.add_parser(
        "backfill",
        help="index the stored decisions that have no index rows",
        description=_BACKFILL_HELP,
    )
    backfill.set_defaults(handler=_index_backfill)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="portorium", description="Portorium risk-management API")
    commands = parser.add_subparsers(dest="command", required=True)

    serve = commands.add_parser("serve", help="run the API")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.set_defaults(handler=_serve)

    db = commands.add_parser("db", help="database maintenance")
    db_commands = db.add_subparsers(dest="db_command", required=True)
    upgrade = db_commands.add_parser("upgrade", help="apply all migrations")
    upgrade.set_defaults(handler=_db_upgrade)

    token = commands.add_parser(
        "dev-token", help="sign a development token (only with PORTORIUM_AUTH_MODE=dev)"
    )
    token.add_argument("--sub", required=True, help="subject, e.g. alice")
    token.add_argument("--roles", required=True, help="comma-separated roles")
    token.add_argument("--ttl", type=int, default=3600, help="lifetime in seconds")
    token.add_argument("--office", help="the office the token is scoped to, e.g. NBO")
    token.set_defaults(handler=_dev_token)
    _add_index_commands(commands)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    handler = args.handler
    result: int = handler(args)
    return result
