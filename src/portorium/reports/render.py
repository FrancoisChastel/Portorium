"""Render a report in a language: the words for the codes it holds.

``render(report, taxonomy, settings, language)`` takes the code-based report and gives the labels
and sentences a reader needs, from the documents the report was signed under:

- from the taxonomy, each finding's type and category labels, its field labels (and an enum
  value's option label), and its report sentence, the type's summary template filled with the
  finding's values;
- from the settings, the names of the control instructed and performed, the scope's label, the
  checklist items' labels and the intelligence category's label.

It is the official report when ``language`` is the settings' ``report_language``; any other
enabled language gives a courtesy translation of the same report (``official: false``). A text
the settings do not have in that language falls back to the report language; a taxonomy text
falls back to the report language, then to the taxonomy's default. A code with no label is shown
as the code. Codes the core itself defines (the result, answers, reason codes, correction paths)
and what the officer wrote are not translated: the console's message catalogues label the first,
and the second stays as written. Printing is the console's job; this returns data, not HTML.

The renderer is versioned like the builder: a report names the renderer version it was signed
with (``header.versions.renderer``), and ``RENDERERS`` keeps every version, so the official text
of an old report can always be produced again from the documents whose hashes it holds.

Pure: values in, values out.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence

from pydantic import BaseModel, ConfigDict

from portorium.configuration.document import Item, SettingsDocument
from portorium.outcomes.taxonomy import LINE_NO, FindingField, FindingType, TaxonomyDocument
from portorium.reports.model import Report, ReportFinding

RENDERER_VERSION = 1
"""The renderer new reports are signed with."""
MISSING = "\u2014"
"""What a sentence shows for a value that was not filled in (an em dash)."""
_PLACEHOLDER = re.compile(r"\{([a-z][a-z0-9_]{0,40})\}")


class _Out(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Labelled(_Out):
    code: str
    text: str


class RenderedField(_Out):
    name: str
    label: str
    value: str | None
    """The value as the report holds it (the line number for ``line_no``)."""
    text: str | None
    """The value as a reader sees it: an enum value's option label, otherwise the value."""
    left_for_risk_office: bool


class RenderedFinding(_Out):
    id: str
    type: Labelled
    category: Labelled
    sentence: str
    fields: list[RenderedField]


class RenderedCheck(_Out):
    item: str
    label: str
    ticked: bool


class RenderedIntelligence(_Out):
    category: Labelled
    note: str


class RenderedReport(_Out):
    renderer_version: int
    language: str
    official: bool
    """``false`` for a courtesy translation: only the report language is official."""
    control_instructed: Labelled
    control_performed: Labelled | None
    scope: Labelled | None
    findings: list[RenderedFinding]
    checklist: list[RenderedCheck]
    intelligence: RenderedIntelligence | None


class LanguageNotEnabled(ValueError):
    """The settings the report was signed under do not enable the language asked for."""


class UnknownRenderer(ValueError):
    """The report names a renderer version this release does not have."""


def _pick(text: Mapping[str, str], order: Sequence[str]) -> str:
    return next((text[language] for language in order if language in text), "")


class _Words:
    """The texts of the two documents, in ``language`` with its fallbacks."""

    def __init__(self, taxonomy: TaxonomyDocument, settings: SettingsDocument, language: str):
        official = settings.report_language
        self._taxonomy_order = [language, official, taxonomy.default_language]
        self._settings_order = [language, official, settings.languages.default]
        self._categories = {category.code: category for category in taxonomy.categories}
        self._settings = settings

    def of_taxonomy(self, text: Mapping[str, str]) -> str:
        return _pick(text, self._taxonomy_order)

    def category(self, code: str) -> Labelled:
        found = self._categories.get(code)
        return Labelled(code=code, text=code if found is None else self.of_taxonomy(found.label))

    def control(self, code: str) -> Labelled:
        wording = self._settings.labels.control_types.get(code)
        text = code if wording is None else _pick(wording.name, self._settings_order)
        return Labelled(code=code, text=text)

    def item(self, items: Sequence[Item], code: str) -> Labelled:
        found = next((item for item in items if item.id == code), None)
        text = code if found is None else _pick(found.label, self._settings_order)
        return Labelled(code=code, text=text)

    def scopes_and_checklist(self, control_type: str | None) -> tuple[list[Item], list[Item]]:
        configured = (
            None if control_type is None else self._settings.control_types.get(control_type)
        )
        if configured is None:
            return [], []
        return configured.physical_scopes, configured.checklist


def _value(field: FindingField, finding: ReportFinding) -> str | None:
    if field.name == LINE_NO:
        return None if finding.line_no is None else str(finding.line_no)
    return finding.fields.get(field.name)


def _field(field: FindingField, finding: ReportFinding, words: _Words) -> RenderedField:
    value = _value(field, finding)
    option = next((item for item in field.options if item.value == value), None)
    return RenderedField(
        name=field.name,
        label=words.of_taxonomy(field.label),
        value=value,
        text=value if option is None else words.of_taxonomy(option.label),
        left_for_risk_office=field.name in finding.left_for_risk_office,
    )


def _finding(finding: ReportFinding, kind: FindingType, words: _Words) -> RenderedFinding:
    fields = [_field(field, finding, words) for field in kind.fields]
    shown = {field.name: field.text for field in fields}
    template = words.of_taxonomy(kind.summary)
    sentence = _PLACEHOLDER.sub(lambda match: shown.get(match.group(1)) or MISSING, template)
    return RenderedFinding(
        id=finding.id,
        type=Labelled(code=kind.code, text=words.of_taxonomy(kind.label)),
        category=words.category(kind.category),
        sentence=sentence,
        fields=fields,
    )


def _render_v1(
    report: Report, taxonomy: TaxonomyDocument, settings: SettingsDocument, language: str
) -> RenderedReport:
    words = _Words(taxonomy, settings, language)
    kinds = {kind.code: kind for kind in taxonomy.types}
    if any(finding.type not in kinds for finding in report.findings):
        raise ValueError("The taxonomy does not have every type the report names.")
    header, signal, scope = report.header, report.intelligence, report.details.scope
    performed = header.control_performed
    scopes, _ = words.scopes_and_checklist(performed)
    _, checklist = words.scopes_and_checklist(header.control_instructed)
    return RenderedReport(
        renderer_version=1,
        language=language,
        official=language == settings.report_language,
        control_instructed=words.control(header.control_instructed),
        control_performed=None if performed is None else words.control(performed),
        scope=None if scope is None else words.item(scopes, scope),
        findings=[_finding(finding, kinds[finding.type], words) for finding in report.findings],
        checklist=[
            RenderedCheck(
                item=line.item, label=words.item(checklist, line.item).text, ticked=line.ticked
            )
            for line in report.checklist
        ],
        intelligence=None
        if signal is None
        else RenderedIntelligence(
            category=words.item(settings.intelligence_categories, signal.category),
            note=signal.note,
        ),
    )


Renderer = Callable[[Report, TaxonomyDocument, SettingsDocument, str], RenderedReport]
RENDERERS: dict[int, Renderer] = {1: _render_v1}


def render(
    report: Report, taxonomy: TaxonomyDocument, settings: SettingsDocument, language: str
) -> RenderedReport:
    """``report`` in ``language``, one of the languages ``settings`` enable, by the renderer the
    report names. ``taxonomy`` and ``settings`` are the documents the report names. Raises
    ``LanguageNotEnabled``, ``UnknownRenderer``, and ``ValueError`` for a finding type the
    taxonomy does not have."""
    if language not in settings.languages.enabled:
        raise LanguageNotEnabled(f"'{language}' is not a language of these settings.")
    version = report.header.versions.renderer
    renderer = RENDERERS.get(version)
    if renderer is None:
        raise UnknownRenderer(f"Renderer version {version} is unknown.")
    return renderer(report, taxonomy, settings, language)
