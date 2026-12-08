"""Seed the development database: a findings list in force and a draft to review.

- Version 1 is the example taxonomy, written by ``admin-a`` and approved by ``admin-b``.
- Version 2 is a draft by ``admin-a`` with three small, visible changes for ``admin-b`` to
  review: a French label reworded, a search word added and an optional field added.

``make dev`` runs it; it does nothing when the database already holds a taxonomy. With
``--another-draft`` it adds a draft by ``admin-a`` that differs from the version in force, by
switching between the two documents above, so the review can be replayed without a reset.

It uses the taxonomy service, so separation of duties and the audit log apply as through the API.
It refuses to run outside development sign-in.
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from portorium.db import create_db_engine, create_session_factory
from portorium.outcomes import taxonomy_service as service
from portorium.outcomes.taxonomy import TaxonomyDocument
from portorium.settings import get_settings

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "taxonomy" / "findings-v1.json"
WRITER = "admin-a"
APPROVER = "admin-b"
CONTAINER_NUMBER = {
    "name": "container_number",
    "type": "string",
    "required": False,
    "label": {"en": "Container number", "fr": "Numéro de conteneur"},
    "hint": {
        "en": "The container in which the shortfall was found, if any.",
        "fr": "Le conteneur dans lequel le manquant a été constaté, le cas échéant.",
    },
}


def _with_review_changes(document: dict[str, Any]) -> dict[str, Any]:
    """A copy of ``document`` with the three changes a reviewer should notice."""
    changed = copy.deepcopy(document)
    types = {kind["code"]: kind for kind in changed["types"]}
    types["VAL.001"]["label"]["fr"] = "Sous-évaluation de la valeur déclarée"
    types["ORG.001"]["keywords"]["en"].append("transhipment")
    fields = types["QTY.001"]["fields"]
    fields.insert(len(fields) - 1, dict(CONTAINER_NUMBER))  # before the closing comment
    return changed


def documents() -> tuple[TaxonomyDocument, TaxonomyDocument]:
    """The example taxonomy, and the same with the review changes."""
    example = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    first = TaxonomyDocument.model_validate(example)
    second = TaxonomyDocument.model_validate(_with_review_changes(first.model_dump(mode="json")))
    return first, second


def seed(session: Session) -> str:
    """Version 1 in force and version 2 waiting, unless a taxonomy already exists."""
    _, total = service.list_taxonomies(session, 1, 0)
    if total:
        return "The development database already holds a findings list; nothing to seed."
    first, second = documents()
    version = service.create_taxonomy(session, first, WRITER).version
    service.approve_taxonomy(session, version, APPROVER, "Example findings list, for development")
    draft = service.create_taxonomy(session, second, WRITER).version
    return f"Version {version} is in force; version {draft} by {WRITER} waits for {APPROVER}."


def add_another_draft(session: Session) -> str:
    """A new draft by the writer that differs from the version in force, if none waits."""
    versions, _ = service.list_taxonomies(session, 200, 0)
    waiting = [item.version for item in versions if item.status == service.DRAFT]
    if waiting:
        return f"Version {waiting[0]} is already waiting for review."
    first, second = documents()
    active = service.active_taxonomy(session)
    in_force = active.document if active is not None else None
    chosen = first if in_force == second.model_dump(mode="json") else second
    draft = service.create_taxonomy(session, chosen, WRITER).version
    return f"Version {draft} by {WRITER} waits for {APPROVER}."


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--another-draft", action="store_true", help="add a draft to review if none waits"
    )
    args = parser.parse_args(argv)
    settings = get_settings()
    if not settings.offers_dev_sign_in:
        sys.stderr.write(
            "seed_dev.py only runs with development sign-in: PORTORIUM_ENV=development, "
            "PORTORIUM_AUTH_MODE=dev and PORTORIUM_DEV_SIGN_IN=true.\n"
        )
        return 1
    engine = create_db_engine(settings.database_url)
    try:
        with create_session_factory(engine)() as session, session.begin():
            message = add_another_draft(session) if args.another_draft else seed(session)
    finally:
        engine.dispose()
    sys.stdout.write(message + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
