"""The checks every localized text passes, in the taxonomy and in the settings alike."""

from __future__ import annotations

import pytest
from pydantic import TypeAdapter, ValidationError

from portorium.localized import Description, Label, LanguageCode

LABEL = TypeAdapter(Label)
DESCRIPTION = TypeAdapter(Description)
KINDS = pytest.mark.parametrize("adapter", [LABEL, DESCRIPTION], ids=["label", "description"])

_INVISIBLE = [
    "\u200b",
    "\u200c",
    "\u200d",
    "\u2060",
    "\ufeff",
    "\u00ad",
    "\U000e0001",
    "\U000e0041",
    "\U000e007f",
    "\ufe00",
    "\ufe0f",
    "\U000e0100",
    "\U000e01ef",
]
"""Zero-width characters, the word joiner, the byte-order mark, the soft hyphen, tag characters
and variation selectors."""


def _refused(adapter: TypeAdapter[dict[str, str]], value: str, fragment: str) -> None:
    with pytest.raises(ValidationError, match=fragment):
        adapter.validate_python({"en": value})


@KINDS
@pytest.mark.parametrize("char", _INVISIBLE, ids=lambda c: f"U+{ord(c):04X}")
def test_a_text_of_only_invisible_characters_counts_as_empty(
    adapter: TypeAdapter[dict[str, str]], char: str
) -> None:
    _refused(adapter, char, "is empty: it has only invisible characters")
    _refused(adapter, f"{char} {char}{char}", "is empty: it has only invisible characters")


def test_a_paragraph_of_invisible_characters_and_line_breaks_counts_as_empty() -> None:
    _refused(DESCRIPTION, "\u200b\n\t\ufeff", "is empty: it has only invisible characters")


@KINDS
@pytest.mark.parametrize(
    "value",
    ["co\u00adoperation", "Zero\u200bwidth", "❤\ufe0f Fragile", "\U0001f469\u200d\U0001f4bb"],
    ids=["soft-hyphen", "zero-width-space", "variation-selector", "zero-width-joiner"],
)
def test_invisible_characters_within_a_visible_text_are_kept(
    adapter: TypeAdapter[dict[str, str]], value: str
) -> None:
    assert adapter.validate_python({"en": value}) == {"en": value}


@KINDS
@pytest.mark.parametrize("separator", ["\u2028", "\u2029", "\u0085"], ids=["LS", "PS", "NEL"])
def test_line_and_paragraph_separators_are_refused_in_every_text(
    adapter: TypeAdapter[dict[str, str]], separator: str
) -> None:
    _refused(adapter, f"First{separator}second", f"U\\+{ord(separator):04X}")


def test_a_paragraph_keeps_its_line_feeds_and_tabs() -> None:
    assert DESCRIPTION.validate_python({"en": "First.\n\tSecond."}) == {"en": "First.\n\tSecond."}


def test_a_label_refuses_line_feeds() -> None:
    _refused(LABEL, "First\nsecond", "U\\+000A")


# --- language tags -------------------------------------------------------------------

TAG = TypeAdapter(LanguageCode)


@pytest.mark.parametrize(
    "tag",
    [
        "en",
        "fr",
        "ast",
        "fr-CH",
        "pt-BR",
        "zh-Hant",
        "es-419",
        "sr-Latn-RS",
        "sr-Cyrl",
        "yue-Hant-HK",
    ],
)
def test_a_language_tag_is_a_language_with_an_optional_script_and_region(tag: str) -> None:
    assert TAG.validate_python(tag) == tag


@pytest.mark.parametrize(
    "tag",
    [
        "f",
        "fran",
        "EN",
        "en-gb",
        "zh-hant",
        "zh-HANT",
        "zh-Han",
        "es-41",
        "es-4190",
        "RS-sr",
        "sr-RS-Latn",
        "en-GB-oxendict",
        "en_GB",
        "en-",
        "en\n",
        "es-\u0664\u0661\u0669",
        "fr-\uff23\uff28",
    ],
    ids=lambda tag: repr(tag),
)
def test_other_language_tags_are_refused(tag: str) -> None:
    with pytest.raises(ValidationError, match="pattern"):
        TAG.validate_python(tag)
