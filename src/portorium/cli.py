"""Command line entry point: ``portorium serve | db upgrade | dev-token``."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

import uvicorn
from pydantic import ValidationError

from portorium.auth.tokens import issue_dev_token
from portorium.logging_config import configure_logging
from portorium.main import create_app
from portorium.migrate import upgrade_to_head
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
    upgrade_to_head(settings.database_url)
    return 0


def _dev_token(args: argparse.Namespace) -> int:
    settings = _load_settings()
    roles = [role for part in args.roles.split(",") if (role := part.strip())]
    try:
        token = issue_dev_token(settings, args.sub, roles, args.ttl)
    except ValueError as error:
        raise SystemExit(str(error)) from None
    sys.stdout.write(token + "\n")
    return 0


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
    token.set_defaults(handler=_dev_token)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    handler = args.handler
    result: int = handler(args)
    return result
