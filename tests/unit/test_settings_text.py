"""Every text in the settings is in the default and the report language, and only in enabled
languages."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from portorium.configuration.document import SettingsDocument
from tests.factories import settings_payload


def _refused(payload: dict[str, Any], fragment: str) -> None:
    with pytest.raises(ValidationError, match=fragment):
        SettingsDocument.model_validate(payload)


def _with_text(path: str, value: dict[str, str]) -> dict[str, Any]:
    """The factory document with the localized text at ``path`` replaced by ``value``."""
    payload = settings_payload()
    labels = payload["labels"]
    physical = payload["control_types"]["physical"]
    owners: dict[str, tuple[dict[str, Any], str]] = {
        "channel name": (labels["channels"]["green"], "name"),
        "channel instruction": (labels["channels"]["red"], "instruction"),
        "control type name": (labels["control_types"]["scanner"], "name"),
        "control type instruction": (labels["control_types"]["scanner"], "instruction"),
        "scope label": (physical["physical_scopes"][1], "label"),
        "checklist label": (physical["checklist"][0], "label"),
    }
    owner, key = owners[path]
    owner[key] = value
    return payload


_WHERE = {
    "channel name": "channel green name",
    "channel instruction": "channel red instruction",
    "control type name": "control type scanner name",
    "control type instruction": "control type scanner instruction",
    "scope label": "control type physical scope partial label",
    "checklist label": "control type physical checklist item packages label",
}


@pytest.mark.parametrize("path", sorted(_WHERE))
def test_text_may_leave_out_languages_other_than_the_default_and_the_report_language(
    path: str,
) -> None:
    document = SettingsDocument.model_validate(_with_text(path, {"en": "Only English"}))

    assert '{"en":"Only English"}' in document.model_dump_json()


@pytest.mark.parametrize("path", sorted(_WHERE))
def test_text_needs_the_default_language(path: str) -> None:
    _refused(
        _with_text(path, {"fr": "Seulement en français"}),
        f"{_WHERE[path]} has no text in the default language 'en'",
    )


@pytest.mark.parametrize("path", sorted(_WHERE))
def test_text_needs_the_report_language(path: str) -> None:
    payload = _with_text(path, {"en": "Only English"})
    payload["report_language"] = "fr"

    _refused(payload, f"{_WHERE[path]} has no text in the report language 'fr'")


@pytest.mark.parametrize("path", sorted(_WHERE))
def test_text_in_a_language_that_is_not_enabled_is_refused(path: str) -> None:
    _refused(
        _with_text(path, {"en": "Yes", "fr": "Oui", "de": "Ja"}),
        f"{_WHERE[path]} has text in 'de', which is not an enabled language",
    )


def test_an_empty_text_is_refused() -> None:
    _refused(_with_text("channel name", {"en": "   "}), "at least 1 character")


@pytest.mark.parametrize(
    ("path", "limit"),
    [
        ("channel name", 200),
        ("scope label", 200),
        ("checklist label", 200),
        ("control type instruction", 2000),
    ],
)
def test_texts_have_a_length_limit(path: str, limit: int) -> None:
    accepted = _with_text(path, {"en": "x" * limit})
    refused = _with_text(path, {"en": "x" * (limit + 1)})

    SettingsDocument.model_validate(accepted)
    _refused(refused, f"at most {limit} characters")


_CONTROLS = ["\x00", "\x1b", "\x0d", "\x7f", "\x85", "\u202e", "\u2066", "\u200f", "\u061c"]


@pytest.mark.parametrize("control", _CONTROLS, ids=lambda c: f"U+{ord(c):04X}")
@pytest.mark.parametrize("path", sorted(_WHERE))
def test_control_and_bidirectional_characters_are_refused(path: str, control: str) -> None:
    _refused(_with_text(path, {"en": f"Scan{control} the goods"}), f"U\\+{ord(control):04X}")


def test_instructions_may_hold_tabs_and_line_breaks() -> None:
    instruction = "Scan the goods.\n\tThen compare the image."

    document = SettingsDocument.model_validate(
        _with_text("control type instruction", {"en": instruction})
    )

    assert document.labels.control_types["scanner"].instruction["en"] == instruction


@pytest.mark.parametrize("path", ["channel name", "scope label", "checklist label"])
def test_names_and_labels_are_single_lines(path: str) -> None:
    _refused(_with_text(path, {"en": "Scan\nthe goods"}), "U\\+000A")


@pytest.mark.parametrize("path", sorted(_WHERE))
def test_a_text_of_only_invisible_characters_is_refused(path: str) -> None:
    _refused(_with_text(path, {"en": "\u200b\ufeff"}), "has only invisible characters")


@pytest.mark.parametrize("separator", ["\u2028", "\u2029"], ids=["LS", "PS"])
@pytest.mark.parametrize("path", sorted(_WHERE))
def test_line_and_paragraph_separators_are_refused(path: str, separator: str) -> None:
    _refused(_with_text(path, {"en": f"Scan{separator}the goods"}), f"U\\+{ord(separator):04X}")
