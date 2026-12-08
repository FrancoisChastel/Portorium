"""Reports signed by an earlier release must still be built and worded the same, to the byte.

Each ``tests/golden/reports/<scenario>.json`` holds a signed report's frozen inputs, its report
JSON, its hash, its signature and its renderings (official, and a French courtesy translation),
captured by ``tests/golden/capture_reports.py``; ``documents.json`` holds the taxonomy and the
settings as stored, and the published report keys they were signed under. Those are the reports
of builder 1 and renderer 1; each later pair of versions has its own folder beside them, with its
own ``documents.json``. Building and rendering every report again with today's code catches any
change to the builder, the renderer, the report's JSON or canonical hashing that would turn a
signed report into a mismatch, before it ships.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from typing import Any

import jwt
import pytest

from portorium.canonical import canonical_json, digest
from portorium.configuration.document import SettingsDocument
from portorium.outcomes.taxonomy import TaxonomyDocument
from portorium.reports.builder import REPORT_BUILDER_VERSION, build_report, report_digest
from portorium.reports.render import render
from portorium.reports.signature import check_signature

REPORTS_DIR = Path(__file__).parents[1] / "golden" / "reports"
SETS = [REPORTS_DIR, *sorted(path for path in REPORTS_DIR.iterdir() if path.is_dir())]
"""Builder 1 and renderer 1 at the root, then one folder per later pair of versions."""
FIXTURES = [
    path
    for folder in SETS
    for path in sorted(folder.glob("*.json"))
    if path.name != "documents.json"
]


def _fixture(path: Path) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return loaded


@cache
def _documents(folder: Path) -> tuple[dict[str, Any], TaxonomyDocument, SettingsDocument]:
    stored = _fixture(folder / "documents.json")
    taxonomy = TaxonomyDocument.model_validate(stored["taxonomy"])
    return stored, taxonomy, SettingsDocument.model_validate(stored["settings"])


def _named(path: Path) -> str:
    return path.stem if path.parent == REPORTS_DIR else f"{path.parent.name}/{path.stem}"


def test_there_is_a_set_for_each_builder_and_the_current_one_is_captured() -> None:
    builders = [_documents(folder)[0]["report_builder_version"] for folder in SETS]
    built = {(path.parent, _fixture(path)["report"]["report_builder_version"]) for path in FIXTURES}

    assert builders == [1, REPORT_BUILDER_VERSION] == [1, 2]
    assert built == {(folder, builder) for folder, builder in zip(SETS, builders, strict=True)}


@pytest.mark.parametrize("folder", SETS, ids=lambda folder: folder.name)
def test_there_is_a_fixture_for_every_kind_of_report(folder: Path) -> None:
    fixtures = [_fixture(path) for path in FIXTURES if path.parent == folder]

    assert {fixture["scenario"] for fixture in fixtures} == {
        "nothing-found",
        "irregularity",
        "inconclusive",
        "not-performed",
        "revision",
    }
    assert {fixture["report"]["result"]["code"] for fixture in fixtures} == {
        "compliant",
        "irregularity",
        "inconclusive",
        "not_performed",
    }


def test_builder_2_counts_the_text_to_finding_plugin_and_keeps_the_sentence_out() -> None:
    fixture = _fixture(SETS[1] / "irregularity.json")

    *_, contribution = fixture["report"]["ai_contributions"]

    assert contribution["capability"] == "text_to_findings"
    assert (contribution["suggestions"], contribution["candidates_used"]) == (2, 1)
    (suggested,) = [
        finding
        for finding in fixture["report"]["findings"]
        if finding["provenance"]["source"] == "text_to_finding"
    ]
    assert suggested["provenance"] == {
        "source": "text_to_finding",
        "suggestion_id": "S1",
        "candidate": 0,
    }
    sentence = fixture["frozen_inputs"]["draft"]["suggestions"][0]["text"]
    assert sentence not in canonical_json(fixture["report"])


@pytest.mark.parametrize("folder", SETS, ids=lambda folder: folder.name)
def test_officer_text_outside_ascii_is_hashed_escaped_in_canonical_json(folder: Path) -> None:
    report = _fixture(folder / "irregularity.json")["report"]

    assert "\u00e9" in report["observations"]
    assert "\U0001f69a" in report["time_notes"][0]["note"]
    assert "\\u00e9" in canonical_json(report)
    assert "\\ud83d\\ude9a" in canonical_json(report)


@pytest.mark.parametrize("path", FIXTURES, ids=_named)
def test_a_signed_report_is_built_again_to_the_same_json_and_hash(path: Path) -> None:
    fixture = _fixture(path)
    documents, taxonomy, settings = _documents(path.parent)

    report = build_report(fixture["frozen_inputs"], taxonomy, settings)

    assert report.stored() == fixture["report"]
    assert report_digest(report) == fixture["report_sha256"]
    assert report.frozen_inputs_sha256 == digest(fixture["frozen_inputs"])
    versions = fixture["frozen_inputs"]["versions"]
    assert (versions["taxonomy_sha256"], versions["settings_sha256"]) == (
        digest(documents["taxonomy"]),
        digest(documents["settings"]),
    )


@pytest.mark.parametrize("path", FIXTURES, ids=_named)
@pytest.mark.parametrize("language", ["en", "fr"])
def test_its_official_and_courtesy_wording_are_rendered_again_the_same(
    path: Path, language: str
) -> None:
    fixture = _fixture(path)
    _, taxonomy, settings = _documents(path.parent)
    report = build_report(fixture["frozen_inputs"], taxonomy, settings)

    rendered = render(report, taxonomy, settings, language)

    assert rendered.model_dump(mode="json") == fixture["renderings"][language]
    assert rendered.official is (language == settings.report_language)


@pytest.mark.parametrize("path", FIXTURES, ids=_named)
def test_its_signature_still_checks_against_the_key_it_was_signed_with(path: Path) -> None:
    fixture = _fixture(path)
    published = _documents(path.parent)[0]["report_keys"]["keys"]
    keys = {
        jwk["kid"]: jwt.PyJWK({k: v for k, v in jwk.items() if k != "retired_at"}).key
        for jwk in published
    }

    checked = check_signature(
        fixture["signature"]["jws"], keys, (), fixture["report_id"], fixture["report_sha256"]
    )

    assert checked == "valid"
    assert fixture["signature"]["key_id"] in keys
