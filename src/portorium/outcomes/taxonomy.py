"""The finding taxonomy: the vocabulary an inspection report is written in.

The taxonomy is data, versioned and approved like the decision policy, never
buried in code. It groups finding types into categories and gives each type its
fields, its report wording in every language, the words an officer may search it
by, the types it cannot be combined with, and the corrections to the declaration
that propose it. See ``docs/outcomes.md``.

Pure: it validates values and holds no state. The rules that need the whole
document are in ``taxonomy_checks``; those of a single type are its own methods.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from portorium.localized import Description, Label, LanguageCode
from portorium.outcomes.taxonomy_checks import document_problems
from portorium.outcomes.taxonomy_text import Keywords, ReferenceText, Template, template_problem
from portorium.problems import MAX_REPORTED_PROBLEMS, repeated, report

__all__ = [
    "CORRECTABLE_PATHS",
    "MAX_REPORTED_PROBLEMS",
    "NUMERIC_PATHS",
    "Category",
    "CorrectionMapping",
    "FieldOption",
    "FindingField",
    "FindingType",
    "Reference",
    "TaxonomyDocument",
]

MAX_LANGUAGES = 16
MAX_CATEGORIES = 32
MAX_TYPES = 500
MAX_FIELDS = 40
MAX_OPTIONS = 100
MAX_CORRECTIONS = 16

LINE_NO = "line_no"
"""The one field that holds the line a finding is about, on a line-level type."""
LINE_NUMBER = "$line_no"

CategoryCode = Annotated[str, StringConstraints(pattern=r"^[A-Z]{2,5}$")]
TypeCode = Annotated[str, StringConstraints(pattern=r"^[A-Z]{2,5}\.[0-9]{3}$")]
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
"""The paths whose correction can go up or down, and whose values are numbers."""
WHOLE_LINE_PATHS = frozenset({"line.added", "line.removed"})
"""A line found but not declared, or declared but not found: it has no single value."""

_VALUE_FIELDS: dict[bool, tuple[frozenset[str], str]] = {
    True: (frozenset({"number", "amount"}), "a number or amount field"),
    False: (frozenset({"string", "text"}), "a string or text field"),
}
"""Which fields a declared or found value may fill, by whether its path is numeric."""


def _is_line_path(path: str) -> bool:
    return path.startswith("line.")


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

    def problems(self) -> Iterator[str]:
        where = f"field '{self.name}'"
        if self.type == "enum" and not self.options:
            yield f"{where}: an enum field needs options"
        if self.type != "enum" and self.options:
            yield f"{where}: only an enum field has options"
        for value in repeated(option.value for option in self.options):
            yield f"{where}: option '{value}' is listed twice"
        if self.name == LINE_NO and self.type != "line":
            yield f"{where} must be of type line"
        if self.type == "line" and self.name != LINE_NO:
            yield f"{where}: a line field must be named {LINE_NO}"


class CorrectionMapping(_Frozen):
    """A correction to the declaration that proposes this finding type."""

    field: CorrectablePath
    direction: Direction
    prefill: dict[FieldName, PrefillSource] = Field(default_factory=dict)

    def problems(self) -> Iterator[str]:
        if self.direction != "any" and self.field not in NUMERIC_PATHS:
            yield f"'{self.direction}' needs a numeric path, and {self.field} is not one"
        sources = set(self.prefill.values())
        if LINE_NUMBER in sources and not _is_line_path(self.field):
            yield f"{self.field} has no line, so {LINE_NUMBER} cannot be used"
        if self.field in WHOLE_LINE_PATHS and sources - {LINE_NUMBER}:
            yield f"only {LINE_NUMBER} can be taken from {self.field}"


class Reference(_Frozen):
    """Where a finding type comes from, such as a WCO instrument.

    ``verified`` stays false until a customs expert has checked the reference.
    """

    text: ReferenceText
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
    """A type with a ``line`` field, which must be ``line_no``, is line-level."""
    conflicts: list[TypeCode] = Field(default_factory=list, max_length=MAX_TYPES)
    """Per line between line-level types, per inspection otherwise."""
    summary: Template
    keywords: Keywords = Field(default_factory=dict)
    correctable_from: list[CorrectionMapping] = Field(
        default_factory=list, max_length=MAX_CORRECTIONS
    )
    wco_ref: Reference | None = None

    @property
    def is_line_level(self) -> bool:
        """Whether a finding of this type is about one line of the declaration."""
        return any(field.type == "line" for field in self.fields)

    def problems(self) -> Iterator[str]:
        for problem in self._problems():
            yield f"type {self.code}: {problem}"

    def _problems(self) -> Iterator[str]:
        prefix = self.category + "."
        if not self.code.startswith(prefix):
            yield f"its code must start with '{prefix}'"
        if self.code in self.conflicts:
            yield "it cannot conflict with itself"
        for other in repeated(self.conflicts):
            yield f"it lists the conflict {other} twice"
        yield from self._field_problems()
        names = {field.name for field in self.fields}
        for language, template in self.summary.items():
            if (problem := template_problem(template, names)) is not None:
                yield f"summary in '{language}' {problem}"
        for mapping in self.correctable_from:
            yield from mapping.problems()
            yield from self._prefill_problems(mapping)

    def _field_problems(self) -> Iterator[str]:
        for name in repeated(field.name for field in self.fields):
            yield f"field '{name}' is listed twice"
        if sum(field.type == "line" for field in self.fields) > 1:
            yield "it has more than one line field"
        for field in self.fields:
            yield from field.problems()

    def _prefill_problems(self, mapping: CorrectionMapping) -> Iterator[str]:
        if _is_line_path(mapping.field) and mapping.prefill.get(LINE_NO) != LINE_NUMBER:
            yield f"a correction on {mapping.field} must fill {LINE_NO} from {LINE_NUMBER}"
        fields = {field.name: field for field in self.fields}
        for key, source in mapping.prefill.items():
            target = fields.get(key)
            if target is None:
                yield f"prefill names '{key}', which is not one of its fields"
            elif (problem := _fill_problem(mapping.field, source, target)) is not None:
                yield f"prefill of '{key}' from {source} on {mapping.field}: {problem}"


def _fill_problem(path: str, source: str, target: FindingField) -> str | None:
    """Why the value ``source`` of a correction on ``path`` cannot fill ``target``."""
    if target.type == "enum":
        return "an enum field is never pre-filled"
    if source == LINE_NUMBER:
        if target.type == "line":
            return None
        return f"needs a line field, and '{target.name}' is {target.type}"
    if path in WHOLE_LINE_PATHS:
        return None  # The mapping itself reports that only the line number is available.
    allowed, wording = _VALUE_FIELDS[path in NUMERIC_PATHS]
    if target.type not in allowed:
        return f"needs {wording}, and '{target.name}' is {target.type}"
    return None


class TaxonomyDocument(_Frozen):
    languages: list[LanguageCode] = Field(min_length=1, max_length=MAX_LANGUAGES)
    """Every text exists in each of these languages. The first is the default."""
    categories: list[Category] = Field(min_length=1, max_length=MAX_CATEGORIES)
    types: list[FindingType] = Field(min_length=1, max_length=MAX_TYPES)

    @model_validator(mode="after")
    def _document_is_consistent(self) -> TaxonomyDocument:
        problems = [problem for kind in self.types for problem in kind.problems()]
        problems.extend(document_problems(self))
        if problems:
            raise ValueError(report(problems))
        return self

    @property
    def default_language(self) -> str:
        return self.languages[0]
