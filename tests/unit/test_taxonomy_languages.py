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
    unit = payload["types"][2]["fields"][2]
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


# --- language tags -------------------------------------------------------------------


def _in(*languages: str) -> dict[str, Any]:
    """The factory document translated into ``languages``, each text marked with its tag."""
    payload = taxonomy_payload()
    payload["languages"] = list(languages)

    def translate(value: Any) -> Any:
        if isinstance(value, dict) and set(value) == {"en", "fr"}:
            return {language: f"{value['en']} [{language}]" for language in languages}
        if isinstance(value, dict):
            return {key: translate(item) for key, item in value.items() if key != "keywords"}
        if isinstance(value, list):
            return [translate(item) for item in value]
        return value

    translated: dict[str, Any] = translate(payload)
    return translated


@pytest.mark.parametrize("languages", [("fr-CH", "de-CH"), ("pt-BR", "en"), ("ast", "en-GB")])
def test_language_may_carry_a_region_or_have_three_letters(languages: tuple[str, ...]) -> None:
    document = TaxonomyDocument.model_validate(_in(*languages))

    assert document.languages == list(languages)
    assert document.default_language == languages[0]


@pytest.mark.parametrize(
    "tag", ["f", "fran", "FR", "fr_CH", "fr-ch", "fr-CHE", "zh-hans", "zh-HANS", "RS-sr"]
)
def test_malformed_language_tag_is_refused(tag: str) -> None:
    _refused(taxonomy_payload(languages=[tag, "en"]), "pattern")


@pytest.mark.parametrize(
    "languages", [("zh-Hant", "zh-Hans"), ("es-419", "en"), ("sr-Latn-RS", "sr-Cyrl-RS")]
)
def test_language_may_carry_a_script_or_a_numeric_region(languages: tuple[str, ...]) -> None:
    document = TaxonomyDocument.model_validate(_in(*languages))

    assert document.languages == list(languages)


# --- characters ----------------------------------------------------------------------

_CONTROLS = ["\x00", "\x07", "\x1b", "\x0d", "\x7f", "\x85", "\u202e", "\u2066", "\u200f", "\u061c"]


def _set(path: str, value: str) -> dict[str, Any]:
    payload = taxonomy_payload()
    kind = payload["types"][0]
    targets: dict[str, tuple[Any, Any]] = {
        "category label": (payload["categories"][0]["label"], "en"),
        "type label": (kind["label"], "fr"),
        "type description": (kind["description"], "en"),
        "summary": (kind["summary"], "en"),
        "field hint": (kind["fields"][2]["hint"], "en"),
        "option label": (payload["types"][2]["fields"][2]["options"][0]["label"], "fr"),
        "keyword": (kind["keywords"]["en"], 0),
        "reference": (kind["wco_ref"], "text"),
    }
    owner, key = targets[path]
    owner[key] = value
    return payload


@pytest.mark.parametrize("control", _CONTROLS, ids=lambda c: f"U+{ord(c):04X}")
@pytest.mark.parametrize(
    "path",
    [
        "category label",
        "type label",
        "type description",
        "summary",
        "field hint",
        "option label",
        "keyword",
        "reference",
    ],
)
def test_control_and_bidirectional_characters_are_refused(path: str, control: str) -> None:
    _refused(_set(path, f"Under{control}valuation"), f"U\\+{ord(control):04X}")


def test_descriptions_and_hints_may_hold_tabs_and_line_breaks() -> None:
    payload = _set("type description", "First line.\n\tSecond line.")
    payload["types"][0]["fields"][2]["hint"]["en"] = "Hint.\n\tMore."

    kind = TaxonomyDocument.model_validate(payload).types[0]

    assert kind.description["en"] == "First line.\n\tSecond line."
    assert kind.fields[2].hint is not None
    assert kind.fields[2].hint["en"] == "Hint.\n\tMore."


@pytest.mark.parametrize("path", ["type label", "summary", "keyword"])
def test_labels_summaries_and_keywords_are_single_lines(path: str) -> None:
    _refused(_set(path, "Under\nvaluation"), "U\\+000A")


@pytest.mark.parametrize(
    "path", ["category label", "type label", "summary", "keyword", "reference"]
)
def test_a_text_of_only_invisible_characters_is_refused(path: str) -> None:
    _refused(_set(path, "\u200b\u00ad"), "has only invisible characters")


@pytest.mark.parametrize("separator", ["\u2028", "\u2029"], ids=["LS", "PS"])
@pytest.mark.parametrize("path", ["type label", "type description", "field hint", "summary"])
def test_line_and_paragraph_separators_are_refused(path: str, separator: str) -> None:
    _refused(_set(path, f"Under{separator}valuation"), f"U\\+{ord(separator):04X}")
