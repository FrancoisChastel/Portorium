"""Localized text: what a person reads, once per language, and the checks it must pass.

A localized text maps a language tag to the text in that language:
``{"en": "...", "fr": "..."}``. Which languages a text must have is decided by
the document that holds it. Texts end up in signed reports, so characters that
could hide or reorder what a reader sees are refused. Pure: values in, values out.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Annotated

from pydantic import AfterValidator, StringConstraints

LanguageCode = Annotated[str, StringConstraints(pattern=r"^[a-z]{2,3}(-[A-Z]{2})?$")]
"""A language, with an optional region: ``en``, ``fr``, ``ast``, ``fr-CH``, ``pt-BR``."""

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


SingleLine = AfterValidator(_refusing_controls(""))
"""Refuses every control and bidirectional character."""
Paragraph = AfterValidator(_refusing_controls("\t\n"))
"""Like ``SingleLine``, but allows tabs and line breaks."""


def bounded(max_length: int) -> StringConstraints:
    """A text stripped of surrounding white space, from 1 to ``max_length`` characters."""
    return StringConstraints(strip_whitespace=True, min_length=1, max_length=max_length)


_LabelText = Annotated[str, bounded(200), SingleLine]
_DescriptionText = Annotated[str, bounded(2000), Paragraph]

Label = dict[LanguageCode, _LabelText]
"""A short name, per language."""
Description = dict[LanguageCode, _DescriptionText]
"""A sentence or a paragraph, per language. Tabs and line breaks are allowed."""


def undeclared_languages(text: Mapping[str, object], languages: Sequence[str]) -> list[str]:
    """Languages that ``text`` uses but the document does not declare."""
    return [language for language in text if language not in languages]
