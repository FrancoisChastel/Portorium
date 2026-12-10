"""Localized text in the finding taxonomy, and the checks it must pass.

Every text a person reads exists once per language: ``{"en": "...", "fr": "..."}``.
The languages themselves are declared by the taxonomy document, so whether a text
is complete can only be judged against that list. The text ends up in signed
reports, so characters that could hide or reorder what a reader sees are refused
(see ``portorium.localized``). Pure: values in, values out.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence
from typing import Annotated

from pydantic import Field

from portorium.localized import LanguageCode, SingleLine, bounded

MAX_KEYWORDS = 20
"""Search words per language and finding type."""

_Template = Annotated[str, bounded(500), SingleLine]
_Keyword = Annotated[str, bounded(64), SingleLine]

ReferenceText = Annotated[str, bounded(500), SingleLine]
"""Where a finding type comes from, in one line."""
Template = dict[LanguageCode, _Template]
"""Report wording with ``{field}`` placeholders, per language."""
Keywords = dict[LanguageCode, Annotated[list[_Keyword], Field(max_length=MAX_KEYWORDS)]]
"""Everyday words an officer may search a finding type by, per language."""

_PLACEHOLDER = re.compile(r"\{([^{}]*)\}")


def language_problem(text: Mapping[str, object], languages: Sequence[str]) -> str | None:
    """Why ``text`` does not have exactly one entry per declared language, or None."""
    for language in languages:
        if language not in text:
            return f"has no '{language}' text"
    for language in text:
        if language not in languages:
            return f"has text in '{language}', which is not a declared language"
    return None


def template_problem(template: str, names: Collection[str]) -> str | None:
    """Why ``template`` cannot be filled from ``names``, or None.

    A placeholder is a name in braces, ``{declared_value}``. Every placeholder
    must be one of ``names``, and a brace that opens or closes nothing is refused
    rather than printed as it stands.
    """
    for name in _PLACEHOLDER.findall(template):
        if name not in names:
            return f"names {{{name}}}, which is not one of its fields"
    rest = _PLACEHOLDER.sub("", template)
    if "{" in rest or "}" in rest:
        return "has an unmatched brace"
    return None
