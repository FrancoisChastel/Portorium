"""Checks that look across a whole taxonomy document, and how problems are reported.

Each check yields a sentence per problem, naming where it is. The document
collects every problem, from these and from each finding type's own checks, and
reports at most ``MAX_REPORTED_PROBLEMS`` of them. Pure: values in, values out.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from typing import TYPE_CHECKING

from portorium.outcomes.taxonomy_text import language_problem, undeclared_languages

if TYPE_CHECKING:
    from portorium.outcomes.taxonomy import TaxonomyDocument

MAX_REPORTED_PROBLEMS = 20


def repeated(values: Iterable[str]) -> list[str]:
    """The values that appear more than once, in order of first appearance."""
    return [value for value, count in Counter(values).items() if count > 1]


def document_problems(document: TaxonomyDocument) -> Iterator[str]:
    yield from _duplicate_codes(document)
    yield from _broken_references(document)
    yield from _one_sided_conflicts(document)
    yield from _language_gaps(document)


def report(problems: list[str]) -> str:
    """Every problem at once, up to a limit, so a long document is not fixed one error
    per attempt and a broken one does not produce an unreadable answer."""
    shown = problems[:MAX_REPORTED_PROBLEMS]
    hidden = len(problems) - len(shown)
    suffix = f"; and {hidden} more" if hidden else ""
    return "; ".join(shown) + suffix


def _duplicate_codes(document: TaxonomyDocument) -> Iterator[str]:
    for language in repeated(document.languages):
        yield f"language '{language}' is declared twice"
    for code in repeated(group.code for group in document.categories):
        yield f"category code '{code}' is used twice"
    for code in repeated(kind.code for kind in document.types):
        yield f"type code '{code}' is used twice"


def _broken_references(document: TaxonomyDocument) -> Iterator[str]:
    categories = {group.code for group in document.categories}
    types = {kind.code for kind in document.types}
    for kind in document.types:
        if kind.category not in categories:
            yield f"type {kind.code}: category '{kind.category}' does not exist"
        for other in kind.conflicts:
            if other not in types:
                yield f"type {kind.code} conflicts with {other}, which does not exist"


def _one_sided_conflicts(document: TaxonomyDocument) -> Iterator[str]:
    """A conflict holds both ways, so both types must say so."""
    listed = {kind.code: set(kind.conflicts) for kind in document.types}
    for kind in document.types:
        for other in kind.conflicts:
            if other != kind.code and other in listed and kind.code not in listed[other]:
                yield (
                    f"type {kind.code} conflicts with {other}, "
                    f"but {other} does not list {kind.code}"
                )


def _texts(document: TaxonomyDocument) -> Iterator[tuple[str, Mapping[str, str]]]:
    """Every localized text in the document, with where it is."""
    for group in document.categories:
        yield f"category {group.code} label", group.label
        yield f"category {group.code} description", group.description
    for kind in document.types:
        yield f"type {kind.code} label", kind.label
        yield f"type {kind.code} description", kind.description
        yield f"type {kind.code} summary", kind.summary
        for field in kind.fields:
            where = f"type {kind.code} field {field.name}"
            yield f"{where} label", field.label
            if field.hint is not None:
                yield f"{where} hint", field.hint
            for option in field.options:
                yield f"{where} option {option.value} label", option.label


def _language_gaps(document: TaxonomyDocument) -> Iterator[str]:
    for where, text in _texts(document):
        if (problem := language_problem(text, document.languages)) is not None:
            yield f"{where} {problem}"
    for kind in document.types:
        for language in undeclared_languages(kind.keywords, document.languages):
            yield (
                f"type {kind.code} keywords have words in '{language}', "
                "which is not a declared language"
            )
