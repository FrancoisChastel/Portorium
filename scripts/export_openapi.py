"""Write what the console is generated from: the API's OpenAPI description and the role table.

The application is built in this process, with development sign-in so that the development
routes are described too. No server runs and no database is touched. The role table lets the
console show each person only what their roles allow; the API still checks every request.
With ``--check`` the files are compared instead of written, and the command fails when one is
stale.

    uv run python scripts/export_openapi.py console/openapi.json --roles console/src/auth/roles.json
    uv run python scripts/export_openapi.py --check console/openapi.json --roles ...
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections.abc import Sequence
from pathlib import Path

from portorium.auth.permissions import ROLE_PERMISSIONS
from portorium.main import create_app
from portorium.settings import Settings

_PLACEHOLDER = "openapi-export-only-not-a-secret-0123456789"
"""Settings need a seed and a development secret; nothing is signed or drawn here."""


def describe() -> str:
    """The OpenAPI description as the console sees it, in a stable textual form."""
    settings = Settings(
        env="development",
        database_url="sqlite://",
        auth_mode="dev",
        dev_auth_secret=_PLACEHOLDER,
        sampling_seed=_PLACEHOLDER,
        sampling_seed_id="openapi-export",
        signing_key_pem=None,
        console_dir=None,
        dev_sign_in=True,
    )
    # The temporary signing key is announced with a warning that does not apply here.
    logging.disable(logging.WARNING)
    try:
        schema = create_app(settings).openapi()
    finally:
        logging.disable(logging.NOTSET)
    return json.dumps(schema, indent=2, ensure_ascii=False) + "\n"


def role_table() -> str:
    """Each role and the permissions it grants, sorted, in a stable textual form."""
    table = {role: sorted(granted) for role, granted in sorted(ROLE_PERMISSIONS.items())}
    return json.dumps(table, indent=2) + "\n"


def _is_current(path: Path, expected: str) -> bool:
    if path.is_file() and path.read_text(encoding="utf-8") == expected:
        return True
    sys.stderr.write(f"{path} is stale. Run `npm run api:generate` in console/ and commit it.\n")
    return False


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("output", type=Path, help="where the OpenAPI description is written")
    parser.add_argument("--roles", type=Path, required=True, help="where the role table is written")
    parser.add_argument("--check", action="store_true", help="fail if a file is stale")
    args = parser.parse_args(argv)
    files = {args.output: describe(), args.roles: role_table()}
    if args.check:
        results = [_is_current(path, expected) for path, expected in files.items()]
        return 0 if all(results) else 1
    for path, expected in files.items():
        path.write_text(expected, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
