"""The finding taxonomy: the vocabulary an inspection report is written in.

The taxonomy is data, versioned and approved like the decision policy, never
buried in code. It groups finding types into categories and gives each type its
fields, its report wording in every language, the words an officer may search it
by, the types it cannot be combined with, and the corrections to the declaration
that propose it. See ``docs/outcomes.md``.

Pure: it validates values and holds no state.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from typing import Annotated, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from portorium.outcomes.taxonomy_text import (
    Description,
    Keywords,
    Label,
    LanguageCode,
    Template,
    language_problem,
    template_problem,
    undeclared_languages,
)

MAX_LANGUAGES = 16
MAX_CATEGORIES = 32
MAX_TYPES = 500
MAX_FIELDS = 40
MAX_OPTIONS = 100
MAX_CORRECTIONS = 16
MAX_REPORTED_PROBLEMS = 20

LINE_NO = "line_no"
"""Placeholder for the line a finding is about; every summary may use it."""

CategoryCode = Annotated[str, StringConstraints(pattern=r"^[A-Z]{2,5}$")]
TypeCode = Annotated[str, StringConstraints(pattern=r"^[A-Z]{2,5}\.\d{3}$")]
FieldName = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,40}$")]
OptionValue = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")]
Severity = Literal["none", "low", "medium", "high"]
FieldType = Literal["string", "number", "amount", "enum", "date", "line", "text"]
Direction = Literal["increase", "decrease", "any"]
PrefillSource = Literal["$declared", "$found", "$line_no"]
"""The declared value, the value found, or the line number of the correction."""

CorrectablePath = Literal[
    "line.customs_value",
    "line.hs_code",
    "line.origin_country",
    "line.quantity",
    "line.unit",
    "line.description",
    "line.gross_weight_kg",
    "line.added",
    "line.removed",
    "declaration.origin_country",
    "declaration.regime_code",
    "declaration.importer",
    "declaration.exporter",
    "declaration.declarant",
    "declaration.fob_value",
    "declaration.cif_value",
]
"""What an officer can correct on the canonical declaration."""

CORRECTABLE_PATHS: tuple[str, ...] = get_args(CorrectablePath)
NUMERIC_PATHS = frozenset(
    {
        "line.customs_value",
        "line.quantity",
        "line.gross_weight_kg",
        "declaration.fob_value",
        "declaration.cif_value",
    }
)
"""The paths whose correction can go up or down."""


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class FieldOption(_Frozen):
    value: OptionValue
    label: Label


class FindingField(_Frozen):
    """One value a finding of this type records."""

    name: FieldName
    type: FieldType
    required: bool
    label: Label
    hint: Description | None = None
    options: list[FieldOption] = Field(default_factory=list, max_length=MAX_OPTIONS)

    @model_validator(mode="after")
    def _options_fit_the_type(self) -> FindingField:
        if self.type == "enum" and not self.options:
            raise ValueError(f"field '{self.name}': an enum field needs options")
        if self.type != "enum" and self.options:
            raise ValueError(f"field '{self.name}': only an enum field has options")
        for value in _repeated(option.value for option in self.options):
            raise ValueError(f"field '{self.name}': option '{value}' is listed twice")
        return self


class CorrectionMapping(_Frozen):
    """A correction to the declaration that proposes this finding type."""

    field: CorrectablePath
    direction: Direction
    prefill: dict[FieldName, PrefillSource] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _direction_fits_the_path(self) -> CorrectionMapping:
        if self.direction != "any" and self.field not in NUMERIC_PATHS:
            raise ValueError(
                f"'{self.direction}' needs a numeric path, and {self.field} is not one"
            )
        return self


class Reference(_Frozen):
    """Where a finding type comes from, such as a WCO instrument.

    ``verified`` stays false until a customs expert has checked the reference.
    """

    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    verified: bool


class Category(_Frozen):
    code: CategoryCode
    label: Label
    description: Description


class FindingType(_Frozen):
    code: TypeCode
    category: CategoryCode
    label: Label
    description: Description
    infraction: bool
    """A finding of an infraction type makes the inspection an irregularity."""
    severity: Severity
    fields: list[FindingField] = Field(default_factory=list, max_length=MAX_FIELDS)
    conflicts: list[TypeCode] = Field(default_factory=list, max_length=MAX_TYPES)
    summary: Template
    keywords: Keywords = Field(default_factory=dict)
    correctable_from: list[CorrectionMapping] = Field(
        default_factory=list, max_length=MAX_CORRECTIONS
    )
    wco_ref: Reference | None = None

    @model_validator(mode="after")
    def _parts_are_consistent(self) -> FindingType:
        problems = list(self._problems())
        if problems:
            raise ValueError(f"type {self.code}: " + "; ".join(problems))
        return self

    def _problems(self) -> Iterator[str]:
        prefix = self.category + "."
        if not self.code.startswith(prefix):
            yield f"its code must start with '{prefix}'"
        if self.code in self.conflicts:
            yield "it cannot conflict with itself"
        names = [field.name for field in self.fields]
        for name in _repeated(names):
            yield f"field '{name}' is listed twice"
        for language, template in self.summary.items():
            if (problem := template_problem(template, {*names, LINE_NO})) is not None:
                yield f"summary in '{language}' {problem}"
        for mapping in self.correctable_from:
            for key in mapping.prefill:
                if key not in names:
                    yield f"prefill names '{key}', which is not one of its fields"


class TaxonomyDocument(_Frozen):
    languages: list[LanguageCode] = Field(min_length=1, max_length=MAX_LANGUAGES)
    """Every text exists in each of these languages. The first is the default."""
    categories: list[Category] = Field(min_length=1, max_length=MAX_CATEGORIES)
    types: list[FindingType] = Field(min_length=1, max_length=MAX_TYPES)

    @model_validator(mode="after")
    def _document_is_consistent(self) -> TaxonomyDocument:
        problems = [*_duplicate_codes(self), *_broken_references(self), *_language_gaps(self)]
        if problems:
            raise ValueError(_report(problems))
        return self

    @property
    def default_language(self) -> str:
        return self.languages[0]


def _repeated(values: Iterable[str]) -> list[str]:
    return [value for value, count in Counter(values).items() if count > 1]


def _duplicate_codes(document: TaxonomyDocument) -> Iterator[str]:
    for language in _repeated(document.languages):
        yield f"language '{language}' is declared twice"
    for code in _repeated(group.code for group in document.categories):
        yield f"category code '{code}' is used twice"
    for code in _repeated(kind.code for kind in document.types):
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


def _report(problems: list[str]) -> str:
    """Every problem at once, so a long document is not fixed one error per attempt."""
    shown = problems[:MAX_REPORTED_PROBLEMS]
    hidden = len(problems) - len(shown)
    suffix = f"; and {hidden} more" if hidden else ""
    return "; ".join(shown) + suffix
