"""Deployment settings: the languages a deployment speaks and how its inspections look.

The settings never change a decision. They name the policy's channels and control
types in each language, say which sections an inspection of each control type
shows and give it a standard checklist, and set the official language of signed
reports. They are versioned and approved by a second person, because the
checklist, the sections and the report language shape what a report contains.
See ``docs/settings.md``.

Codes are not checked against a policy: settings can be approved before or after
the policy that uses them. ``coverage`` compares the two instead.

Pure: it validates values and holds no state.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import Annotated, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from portorium.localized import Description, Label, LanguageCode
from portorium.problems import repeated, report
from portorium.rules.models import Code

__all__ = [
    "MAX_CHECKLIST_ITEMS",
    "MAX_CODES",
    "MAX_INTELLIGENCE_CATEGORIES",
    "MAX_LANGUAGES",
    "MAX_SCOPES",
    "SECTIONS",
    "ControlTypeSettings",
    "Item",
    "Labels",
    "Languages",
    "SettingsDocument",
    "Wording",
]

MAX_LANGUAGES = 16
MAX_CODES = 64
"""Channels or control types labelled, and control types configured."""
MAX_CHECKLIST_ITEMS = 50
MAX_SCOPES = 20
MAX_INTELLIGENCE_CATEGORIES = 50

Section = Literal[
    "documents",
    "scanner_result",
    "physical_examination",
    "declarant_presence",
    "seals",
    "samples",
]
"""A part of the inspection form."""
SECTIONS: tuple[str, ...] = get_args(Section)
PHYSICAL_EXAMINATION = "physical_examination"

ItemId = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,40}$")]
"""What a report records for a checklist item or a scope, whatever the language."""


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Languages(_Frozen):
    enabled: list[LanguageCode] = Field(min_length=1, max_length=MAX_LANGUAGES)
    default: LanguageCode
    """What the console shows when a text is not in the reader's language."""


class Wording(_Frozen):
    """How a channel or a control type is named and what it tells the officer to do."""

    name: Label
    instruction: Description


class Labels(_Frozen):
    channels: dict[Code, Wording] = Field(default_factory=dict, max_length=MAX_CODES)
    control_types: dict[Code, Wording] = Field(default_factory=dict, max_length=MAX_CODES)


class Item(_Frozen):
    """A checklist item, a scope of physical examination or an intelligence category."""

    id: ItemId
    label: Label


class ControlTypeSettings(_Frozen):
    """What an inspection of one control type shows."""

    sections: list[Section] = Field(default_factory=list, max_length=len(SECTIONS))
    """In the order the inspection shows them."""
    physical_scopes: list[Item] = Field(default_factory=list, max_length=MAX_SCOPES)
    """How far a physical examination went; only with the physical examination section."""
    checklist: list[Item] = Field(default_factory=list, max_length=MAX_CHECKLIST_ITEMS)
    """The standard steps of this kind of inspection, in order. Required when it shows a
    section, so that an inspection given no reason is still guided (ADR 0013)."""

    def problems(self) -> Iterator[str]:
        for section in repeated(self.sections):
            yield f"section '{section}' is listed twice"
        if self.sections and not self.checklist:
            yield "it shows sections, so it needs a checklist"
        examined = PHYSICAL_EXAMINATION in self.sections
        if self.physical_scopes and not examined:
            yield f"physical scopes need the {PHYSICAL_EXAMINATION} section"
        if examined and not self.physical_scopes:
            yield f"the {PHYSICAL_EXAMINATION} section needs at least one scope"
        for scope in repeated(scope.id for scope in self.physical_scopes):
            yield f"scope '{scope}' is listed twice"
        for step in repeated(step.id for step in self.checklist):
            yield f"checklist item '{step}' is listed twice"


class SettingsDocument(_Frozen):
    languages: Languages
    report_language: LanguageCode
    """The official language in which inspection reports are signed and printed."""
    labels: Labels = Field(default_factory=Labels)
    control_types: dict[Code, ControlTypeSettings] = Field(
        default_factory=dict, max_length=MAX_CODES
    )
    intelligence_categories: list[Item] = Field(
        default_factory=list, max_length=MAX_INTELLIGENCE_CATEGORIES
    )
    """What an intelligence signal recorded with an inspection can be about, in order. Without
    any, inspections record no intelligence signal."""

    @model_validator(mode="after")
    def _document_is_consistent(self) -> SettingsDocument:
        problems = [*self._language_problems(), *self._control_type_problems()]
        problems.extend(self._text_problems())
        if problems:
            raise ValueError(report(problems))
        return self

    def _language_problems(self) -> Iterator[str]:
        enabled = self.languages.enabled
        for language in repeated(enabled):
            yield f"language '{language}' is enabled twice"
        if self.languages.default not in enabled:
            yield f"the default language '{self.languages.default}' is not enabled"
        if self.report_language not in enabled:
            yield f"the report language '{self.report_language}' is not enabled"

    def _control_type_problems(self) -> Iterator[str]:
        for code, settings in self.control_types.items():
            for problem in settings.problems():
                yield f"control type {code}: {problem}"
        for category in repeated(item.id for item in self.intelligence_categories):
            yield f"intelligence category '{category}' is listed twice"

    def _text_problems(self) -> Iterator[str]:
        """Every text is in the default and the report language, and only in enabled ones,
        so the console's fallback and the signed report always have their text."""
        enabled = self.languages.enabled
        required = {self.languages.default: "default"}
        required.setdefault(self.report_language, "report")
        for where, text in self._texts():
            for language in text:
                if language not in enabled:
                    yield f"{where} has text in '{language}', which is not an enabled language"
            for language, role in required.items():
                if language in enabled and language not in text:
                    yield f"{where} has no text in the {role} language '{language}'"

    def _texts(self) -> Iterator[tuple[str, Mapping[str, str]]]:
        """Every localized text in the document, with where it is."""
        for kind, wordings in (
            ("channel", self.labels.channels),
            ("control type", self.labels.control_types),
        ):
            for code, wording in wordings.items():
                yield f"{kind} {code} name", wording.name
                yield f"{kind} {code} instruction", wording.instruction
        for code, settings in self.control_types.items():
            for scope in settings.physical_scopes:
                yield f"control type {code} scope {scope.id} label", scope.label
            for step in settings.checklist:
                yield f"control type {code} checklist item {step.id} label", step.label
        for category in self.intelligence_categories:
            yield f"intelligence category {category.id} label", category.label
