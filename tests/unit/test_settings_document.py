"""The deployment settings document: languages, labels and how each control type is inspected."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from portorium.configuration.document import (
    MAX_CHECKLIST_ITEMS,
    MAX_CODES,
    MAX_LANGUAGES,
    MAX_SCOPES,
    SECTIONS,
    SettingsDocument,
)
from portorium.problems import MAX_REPORTED_PROBLEMS
from tests.factories import item, settings, settings_payload, text, wording


def _refused(payload: dict[str, Any], fragment: str) -> None:
    with pytest.raises(ValidationError, match=fragment):
        SettingsDocument.model_validate(payload)


def _languages(enabled: list[str], default: str = "en") -> dict[str, Any]:
    return {"enabled": enabled, "default": default}


def test_complete_settings_are_accepted_as_given() -> None:
    document = settings()

    assert document.languages.enabled == ["en", "fr"]
    assert (document.languages.default, document.report_language) == ("en", "en")
    assert document.labels.control_types["scanner"].name == {
        "en": "Scanner inspection",
        "fr": "Contrôle au scanner",
    }
    physical = document.control_types["physical"]
    assert physical.sections == ["documents", "physical_examination", "seals"]
    assert [scope.id for scope in physical.physical_scopes] == ["full", "partial"]
    assert [entry.id for entry in physical.checklist] == ["packages", "seals"]


def test_only_the_languages_are_required() -> None:
    document = SettingsDocument.model_validate(
        {"languages": _languages(["en"]), "report_language": "en"}
    )

    assert (document.labels.channels, document.labels.control_types) == ({}, {})
    assert document.control_types == {}


def test_a_control_type_shows_nothing_unless_told_to() -> None:
    document = settings(control_types={"none": {}})

    assert document.control_types["none"].model_dump() == {
        "sections": [],
        "physical_scopes": [],
        "checklist": [],
    }


@pytest.mark.parametrize(
    "payload",
    [
        settings_payload(unknown=1),
        settings_payload(languages={**_languages(["en"]), "fallback": "en"}),
        settings_payload(labels={"channels": {}, "control_types": {}, "offices": {}}),
        settings_payload(control_types={"none": {"sections": [], "steps": []}}),
    ],
    ids=["document", "languages", "labels", "control type"],
)
def test_unknown_keys_are_refused(payload: dict[str, Any]) -> None:
    _refused(payload, "Extra inputs are not permitted")


# --- languages -----------------------------------------------------------------------


def test_at_least_one_language_is_enabled() -> None:
    _refused(settings_payload(languages=_languages([])), "at least 1 item")


def test_at_most_sixteen_languages_are_enabled() -> None:
    many = ["en", "fr", *(f"a{chr(ord('a') + n)}" for n in range(MAX_LANGUAGES - 1))]

    _refused(settings_payload(languages=_languages(many)), f"at most {MAX_LANGUAGES} items")


def test_a_language_is_enabled_once() -> None:
    _refused(
        settings_payload(languages=_languages(["en", "fr", "en"])),
        "language 'en' is enabled twice",
    )


def test_default_language_is_enabled() -> None:
    _refused(
        settings_payload(languages=_languages(["en", "fr"], default="pt")),
        "the default language 'pt' is not enabled",
    )


def test_report_language_is_enabled() -> None:
    _refused(settings_payload(report_language="pt"), "the report language 'pt' is not enabled")


@pytest.mark.parametrize("tag", ["f", "fran", "FR", "fr_CH", "fr-ch", "zh-Hans", ""])
@pytest.mark.parametrize("where", ["enabled", "default", "report"])
def test_malformed_language_tag_is_refused(tag: str, where: str) -> None:
    payload = settings_payload()
    if where == "enabled":
        payload["languages"]["enabled"] = ["en", tag]
    elif where == "default":
        payload["languages"]["default"] = tag
    else:
        payload["report_language"] = tag

    _refused(payload, "pattern")


def test_languages_may_carry_a_region() -> None:
    green = {
        "name": {"fr-CH": "Vert", "de-CH": "Grün"},
        "instruction": {"fr-CH": "Mainlevée", "de-CH": "Freigabe"},
    }

    document = SettingsDocument.model_validate(
        {
            "languages": _languages(["fr-CH", "de-CH"], default="fr-CH"),
            "report_language": "de-CH",
            "labels": {"channels": {"green": green}},
        }
    )

    assert document.labels.channels["green"].name["de-CH"] == "Grün"
    assert document.report_language == "de-CH"


# --- localized text ------------------------------------------------------------------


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


_CONTROLS = ["\x00", "\x1b", "\x0d", "\x7f", "\x85", "‮", "⁦", "‏", "؜"]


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


# --- codes ---------------------------------------------------------------------------


@pytest.mark.parametrize("code", ["Scanner", "x-ray", "1st", "", "a" * 33])
@pytest.mark.parametrize("where", ["channel label", "control type label", "control type"])
def test_codes_follow_the_policy_code_pattern(code: str, where: str) -> None:
    payload = settings_payload()
    if where == "channel label":
        payload["labels"]["channels"][code] = wording(("A", "A"), ("B", "B"))
    elif where == "control type label":
        payload["labels"]["control_types"][code] = wording(("A", "A"), ("B", "B"))
    else:
        payload["control_types"][code] = {}

    _refused(payload, "pattern")


def _codes(count: int) -> list[str]:
    return [f"code_{n}" for n in range(count)]


@pytest.mark.parametrize("where", ["channels", "control_types"])
def test_at_most_sixty_four_codes_are_labelled(where: str) -> None:
    labels: dict[str, Any] = {"channels": {}, "control_types": {}}
    labels[where] = {code: wording(("A", "A"), ("B", "B")) for code in _codes(MAX_CODES)}
    payload = settings_payload(labels=labels, control_types={})

    SettingsDocument.model_validate(payload)
    labels[where]["one_more"] = wording(("A", "A"), ("B", "B"))
    _refused(payload, f"at most {MAX_CODES} items")


def test_at_most_sixty_four_control_types_are_configured() -> None:
    payload = settings_payload(control_types={code: {} for code in _codes(MAX_CODES)})

    SettingsDocument.model_validate(payload)
    payload["control_types"]["one_more"] = {}
    _refused(payload, f"at most {MAX_CODES} items")


# --- sections, scopes and checklists -------------------------------------------------


def test_every_section_can_be_shown() -> None:
    sections = list(SECTIONS)

    document = settings(
        control_types={
            "physical": {"sections": sections, "physical_scopes": [item("full", "A", "B")]}
        }
    )

    assert document.control_types["physical"].sections == [
        "documents",
        "scanner_result",
        "physical_examination",
        "declarant_presence",
        "seals",
        "samples",
    ]


def test_an_unknown_section_is_refused() -> None:
    _refused(settings_payload(control_types={"scanner": {"sections": ["x_ray"]}}), "x_ray")


def test_a_section_is_listed_once() -> None:
    _refused(
        settings_payload(control_types={"scanner": {"sections": ["documents", "documents"]}}),
        "control type scanner: section 'documents' is listed twice",
    )


def test_physical_scopes_need_the_physical_examination_section() -> None:
    scanner = {"sections": ["scanner_result"], "physical_scopes": [item("full", "A", "B")]}

    _refused(
        settings_payload(control_types={"scanner": scanner}),
        "control type scanner: physical scopes need the physical_examination section",
    )


def test_physical_examination_needs_at_least_one_scope() -> None:
    _refused(
        settings_payload(control_types={"physical": {"sections": ["physical_examination"]}}),
        "control type physical: the physical_examination section needs at least one scope",
    )


def test_scope_ids_are_unique_within_a_control_type() -> None:
    payload = settings_payload()
    scopes = payload["control_types"]["physical"]["physical_scopes"]
    scopes.append(item("full", "Again", "Encore"))

    _refused(payload, "control type physical: scope 'full' is listed twice")


def test_checklist_ids_are_unique_within_a_control_type_but_not_across_them() -> None:
    payload = settings_payload()
    payload["control_types"]["scanner"]["checklist"].append(item("seals", "Seals", "Scellés"))
    SettingsDocument.model_validate(payload)

    payload["control_types"]["physical"]["checklist"].append(item("packages", "A", "B"))
    _refused(payload, "control type physical: checklist item 'packages' is listed twice")


def test_checklist_keeps_its_order() -> None:
    steps = [item(f"step_{n}", f"Step {n}", f"Étape {n}") for n in (3, 1, 2)]

    document = settings(control_types={"documentary": {"checklist": steps}})

    assert [entry.id for entry in document.control_types["documentary"].checklist] == [
        "step_3",
        "step_1",
        "step_2",
    ]


@pytest.mark.parametrize("item_id", ["Seals", "1st", "check-seals", "", "a" * 42, "é"])
@pytest.mark.parametrize("where", ["checklist", "physical_scopes"])
def test_item_ids_are_lower_case_identifiers(item_id: str, where: str) -> None:
    payload = settings_payload()
    payload["control_types"]["physical"][where].append(item(item_id, "A", "B"))

    _refused(payload, "pattern")


def test_an_item_id_may_have_forty_one_characters() -> None:
    longest = "a" * 41

    document = settings(control_types={"documentary": {"checklist": [item(longest, "A", "B")]}})

    assert document.control_types["documentary"].checklist[0].id == longest


def test_a_checklist_has_at_most_fifty_items() -> None:
    steps = [item(f"step_{n}", "Step", "Étape") for n in range(MAX_CHECKLIST_ITEMS)]
    payload = settings_payload(control_types={"documentary": {"checklist": steps}})

    SettingsDocument.model_validate(payload)
    steps.append(item("one_more", "Step", "Étape"))
    _refused(payload, f"at most {MAX_CHECKLIST_ITEMS} items")


def test_physical_examination_has_at_most_twenty_scopes() -> None:
    scopes = [item(f"scope_{n}", "Scope", "Portée") for n in range(MAX_SCOPES + 1)]
    physical = {"sections": ["physical_examination"], "physical_scopes": scopes}

    _refused(settings_payload(control_types={"physical": physical}), f"at most {MAX_SCOPES} items")


# --- reporting -----------------------------------------------------------------------


def test_every_problem_is_reported_at_once() -> None:
    payload = settings_payload(report_language="pt")
    payload["labels"]["channels"]["green"]["name"] = text("Green", "Vert") | {"de": "Grün"}
    payload["control_types"]["scanner"]["sections"] = ["documents", "documents"]

    with pytest.raises(ValidationError) as refused:
        SettingsDocument.model_validate(payload)

    message = str(refused.value)
    assert "the report language 'pt' is not enabled" in message
    assert "channel green name has text in 'de'" in message
    assert "control type scanner: section 'documents' is listed twice" in message


def test_reported_problems_are_capped() -> None:
    labels: dict[str, Any] = {"control_types": {}}
    labels["channels"] = {
        code: {"name": {"fr": "x"}, "instruction": {"fr": "y"}}
        for code in _codes(MAX_REPORTED_PROBLEMS)
    }

    with pytest.raises(ValidationError) as refused:
        SettingsDocument.model_validate(settings_payload(labels=labels))

    assert f"and {MAX_REPORTED_PROBLEMS} more" in str(refused.value)
