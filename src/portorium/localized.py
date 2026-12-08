"""Localized text: what a person reads, once per language, and the checks it must pass.

A localized text maps a language tag to the text in that language:
``{"en": "...", "fr": "..."}``. Which languages a text must have is decided by
the document that holds it. Texts end up in signed reports, so characters that
could hide, reorder or break what a reader sees are refused, and a text made
only of invisible characters counts as empty. Pure: values in, values out.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Annotated

from pydantic import AfterValidator, StringConstraints

LanguageCode = Annotated[
    str, StringConstraints(pattern=r"^[a-z]{2,3}(-[A-Z][a-z]{3})?(-([A-Z]{2}|[0-9]{3}))?$")
]
"""A BCP 47 tag in its common shape and canonical case, in ASCII: a language of two or
three letters, an optional script of four letters and an optional region of two letters
or three digits. ``en``, ``ast``, ``fr-CH``, ``zh-Hant``, ``es-419``, ``sr-Latn-RS``."""

_BIDI_CONTROLS = frozenset(
    chr(code) for code in (0x061C, 0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x2066, 0x206A))
)
"""Marks that reorder or isolate text: ALM, LRM, RLM, LRE to RLO, LRI to PDI."""
_C0_END = 0x20
_C1_FIRST, _C1_LAST = 0x7F, 0x9F
"""DEL and the C1 control characters, among them NEL (U+0085)."""
_SEPARATORS = frozenset(chr(code) for code in (0x2028, 0x2029))
"""The line and paragraph separators. A paragraph breaks its lines with a line feed."""
_INVISIBLE = frozenset(chr(code) for code in (0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF, 0x00AD))
"""Zero-width space, non-joiner and joiner, word joiner, byte-order mark, soft hyphen."""
_INVISIBLE_RANGES = ((0xE0000, 0xE007F), (0xFE00, 0xFE0F), (0xE0100, 0xE01EF))
"""Tag characters, and the two blocks of variation selectors."""


def _is_invisible(char: str) -> bool:
    if char in _INVISIBLE or char.isspace():
        return True
    code = ord(char)
    return any(first <= code <= last for first, last in _INVISIBLE_RANGES)


def _refusing_controls(allowed: str) -> Callable[[str], str]:
    """A check that refuses control and bidirectional characters, except ``allowed``, and
    line or paragraph separators, and that a text has something visible in it."""

    def check(value: str) -> str:
        for char in value:
            code = ord(char)
            control = code < _C0_END or _C1_FIRST <= code <= _C1_LAST
            if (control and char not in allowed) or char in _BIDI_CONTROLS:
                raise ValueError(f"contains the control character U+{code:04X}")
            if char in _SEPARATORS:
                raise ValueError(f"contains the separator U+{code:04X}")
        if all(_is_invisible(char) for char in value):
            raise ValueError("is empty: it has only invisible characters")
        return value

    return check


SingleLine = AfterValidator(_refusing_controls(""))
"""Refuses every control and bidirectional character and every line break."""
Paragraph = AfterValidator(_refusing_controls("\t\n"))
"""Like ``SingleLine``, but allows tabs and line feeds."""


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
