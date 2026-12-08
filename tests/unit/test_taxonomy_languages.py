"""Every text in a taxonomy exists once per declared language, and nowhere else."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from portorium.outcomes.taxonomy import TaxonomyDocument
from tests.factories import finding_type, taxonomy_payload


def _refused(payload: dict[str, Any], fragment: str) -> None:
    with pytest.raises(ValidationError, match=fragment):
        TaxonomyDocument.model_validate(payload)


def _drop_french(localized: dict[str, str]) -> dict[str, str]:
    return {"en": localized["en"]}


def _without_french(path: str) -> dict[str, Any]:
    """The factory document with the French text at ``path`` removed."""
    payload = taxonomy_payload()
    kind = payload["types"][0]
    unit = payload["types"][2]["fields"][1]
    targets: dict[str, tuple[dict[str, Any], str]] = {
        "category label": (payload["categories"][0], "label"),
        "category description": (payload["categories"][1], "description"),
        "type label": (kind, "label"),
        "type description": (kind, "description"),
        "type summary": (kind, "summary"),
        "field label": (kind["fields"][1], "label"),
        "field hint": (kind["fields"][2], "hint"),
        "option label": (unit["options"][0], "label"),
    }
    owner, key = targets[path]
    owner[key] = _drop_french(owner[key])
    return payload


@pytest.mark.parametrize(
    ("path", "fragment"),
    [
        ("category label", "category VAL label has no 'fr' text"),
        ("category description", "category QTY description has no 'fr' text"),
        ("type label", "type VAL.001 label has no 'fr' text"),
        ("type description", "type VAL.001 description has no 'fr' text"),
        ("type summary", "type VAL.001 summary has no 'fr' text"),
        ("field label", "type VAL.001 field declared_value label has no 'fr' text"),
        ("field hint", "type VAL.001 field found_value hint has no 'fr' text"),
        ("option label", "type QTY.003 field unit option pcs label has no 'fr' text"),
    ],
)
def test_every_text_covers_every_declared_language(path: str, fragment: str) -> None:
    _refused(_without_french(path), fragment)


def test_text_in_an_undeclared_language_is_refused() -> None:
    payload = taxonomy_payload()
    payload["types"][0]["label"] = {**payload["types"][0]["label"], "de": "Unterbewertung"}

    _refused(payload, "type VAL.001 label has text in 'de', which is not a declared language")


def test_keywords_in_an_undeclared_language_are_refused() -> None:
    _refused(
        taxonomy_payload(types=[finding_type(keywords={"en": ["price"], "de": ["Preis"]})]),
        "type VAL.001 keywords have words in 'de', which is not a declared language",
    )


def test_adding_a_language_requires_every_text_in_it() -> None:
    _refused(taxonomy_payload(languages=["en", "fr", "pt"]), "has no 'pt' text")


def test_every_problem_is_reported_at_once() -> None:
    payload = taxonomy_payload()
    payload["categories"][0]["label"] = _drop_french(payload["categories"][0]["label"])
    payload["types"][1]["conflicts"] = ["VAL.009"]

    with pytest.raises(ValidationError) as refused:
        TaxonomyDocument.model_validate(payload)

    message = str(refused.value)
    assert "category VAL label has no 'fr' text" in message
    assert "type VAL.002 conflicts with VAL.009" in message
