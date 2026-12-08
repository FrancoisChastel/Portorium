"""Localized text in the finding taxonomy, and the checks it must pass.

Every text a person reads exists once per language: ``{"en": "...", "fr": "..."}``.
The languages themselves are declared by the taxonomy document, so whether a text
is complete can only be judged against that list. The text ends up in signed
reports, so characters that could hide or reorder what a reader sees are refused.
Pure: values in, values out.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Mapping, Sequence
from typing import Annotated

from pydantic import AfterValidator, Field, StringConstraints

LanguageCode = Annotated[str, StringConstraints(pattern=r"^[a-z]{2,3}(-[A-Z]{2})?$")]
"""A language, with an optional region: ``en``, ``fr``, ``ast``, ``fr-CH``, ``pt-BR``."""

MAX_KEYWORDS = 20
"""Search words per language and finding type."""

_BIDI_CONTROLS = frozenset(
    chr(code) for code in (0x061C, 0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x2066, 0x206A))
)
"""Marks that reorder or isolate text: ALM, LRM, RLM, LRE to RLO, LRI to PDI."""
_C0_END = 0x20
_C1_FIRST, _C1_LAST = 0x7F, 0x9F
"""DEL and the C1 control characters."""


def _refusing_controls(allowed: str) -> Callable[[str], str]:
    """A check that refuses control and bidirectional characters, except ``allowed``."""

    def check(value: str) -> str:
        for char in value:
            code = ord(char)
            control = code < _C0_END or _C1_FIRST <= code <= _C1_LAST
            if (control and char not in allowed) or char in _BIDI_CONTROLS:
                raise ValueError(f"contains the control character U+{code:04X}")
        return value

    return check


_SingleLine = AfterValidator(_refusing_controls(""))
_Paragraph = AfterValidator(_refusing_controls("\t\n"))


def _text(max_length: int) -> StringConstraints:
    return StringConstraints(strip_whitespace=True, min_length=1, max_length=max_length)


_Label = Annotated[str, _text(200), _SingleLine]
_Description = Annotated[str, _text(2000), _Paragraph]
_Template = Annotated[str, _text(500), _SingleLine]
_Keyword = Annotated[str, _text(64), _SingleLine]

ReferenceText = Annotated[str, _text(500), _SingleLine]
"""Where a finding type comes from, in one line."""
Label = dict[LanguageCode, _Label]
"""A short name, per language."""
Description = dict[LanguageCode, _Description]
"""A sentence or a paragraph, per language. Tabs and line breaks are allowed."""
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


def undeclared_languages(keywords: Mapping[str, object], languages: Sequence[str]) -> list[str]:
    """Languages that ``keywords`` uses but the document does not declare."""
    return [language for language in keywords if language not in languages]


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
