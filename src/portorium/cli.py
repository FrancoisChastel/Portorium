"""Command line entry point: ``portorium serve | db upgrade | dev-token | index aggregate``."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from datetime import date

import uvicorn
from pydantic import ValidationError
from sqlalchemy.orm import Session

from portorium.auth.tokens import issue_dev_token
from portorium.db import create_db_engine, utcnow
from portorium.index.aggregates import count_closed_days, last_closed_day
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


def _index_aggregate(args: argparse.Namespace) -> int:
    settings = _load_settings()
    configure_logging()
    now = utcnow()
    engine = create_db_engine(settings.database_url)
    try:
        with Session(engine) as session:
            counted = count_closed_days(session, args.through, now)
    finally:
        engine.dispose()
    if counted:
        sys.stdout.write(f"Counted {len(counted)} day(s), {counted[0]} to {counted[-1]}.\n")
    else:
        sys.stdout.write("No day left to count.\n")
    closed = last_closed_day(now)
    if args.through > closed:
        sys.stdout.write(f"Days after {closed} are not closed yet and were not counted.\n")
    return 0


_AGGREGATE_HELP = """\
Count decisions and rule hits per UTC day, for every day up to --through that has not been
counted yet, starting from the day of the first decision. Each day is written once and never
changed, so the command is safe to run again, for example every night. A day is counted only
once it is closed: ten minutes after it ends, in UTC. Statistics use these counts for counted
days and the decision index for the rest, so their figures are the same either way."""


def _add_index_commands(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    index = commands.add_parser("index", help="decision index maintenance")
    index_commands = index.add_subparsers(dest="index_command", required=True)
    aggregate = index_commands.add_parser(
        "aggregate",
        help="count the closed days not counted yet",
        description=_AGGREGATE_HELP,
    )
    aggregate.add_argument(
        "--through",
        required=True,
        type=date.fromisoformat,
        metavar="YYYY-MM-DD",
        help="the last UTC day to count; days that are not closed yet are left for a later run",
    )
    aggregate.set_defaults(handler=_index_aggregate)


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
    _add_index_commands(commands)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    handler = args.handler
    result: int = handler(args)
    return result
