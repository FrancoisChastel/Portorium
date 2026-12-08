"""Reports signed by an earlier release must still be built and worded the same, to the byte.

Each ``tests/golden/reports/<scenario>.json`` holds a signed report's frozen inputs, its report
JSON, its hash, its signature and its renderings (official, and a French courtesy translation),
captured by ``tests/golden/capture_reports.py``; ``documents.json`` holds the taxonomy and the
settings as stored, and the published report keys they were signed under. Building and rendering
every report again with today's code catches any change to the builder, the renderer, the report's
JSON or canonical hashing that would turn a signed report into a mismatch, before it ships.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jwt
import pytest

from portorium.canonical import canonical_json, digest
from portorium.configuration.document import SettingsDocument
from portorium.outcomes.taxonomy import TaxonomyDocument
from portorium.reports.builder import build_report, report_digest
from portorium.reports.render import render
from portorium.reports.signature import check_signature

REPORTS_DIR = Path(__file__).parents[1] / "golden" / "reports"
DOCUMENTS = json.loads((REPORTS_DIR / "documents.json").read_text(encoding="utf-8"))
FIXTURES = sorted(path for path in REPORTS_DIR.glob("*.json") if path.name != "documents.json")
TAXONOMY = TaxonomyDocument.model_validate(DOCUMENTS["taxonomy"])
SETTINGS = SettingsDocument.model_validate(DOCUMENTS["settings"])


def _fixture(path: Path) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return loaded


def test_there_is_a_fixture_for_every_kind_of_report() -> None:
    fixtures = [_fixture(path) for path in FIXTURES]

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


def test_officer_text_outside_ascii_is_hashed_escaped_in_canonical_json() -> None:
    report = _fixture(REPORTS_DIR / "irregularity.json")["report"]

    assert "\u00e9" in report["observations"]
    assert "\U0001f69a" in report["time_notes"][0]["note"]
    assert "\\u00e9" in canonical_json(report)
    assert "\\ud83d\\ude9a" in canonical_json(report)


@pytest.mark.parametrize("path", FIXTURES, ids=lambda path: path.stem)
def test_a_signed_report_is_built_again_to_the_same_json_and_hash(path: Path) -> None:
    fixture = _fixture(path)

    report = build_report(fixture["frozen_inputs"], TAXONOMY, SETTINGS)

    assert report.stored() == fixture["report"]
    assert report_digest(report) == fixture["report_sha256"]
    assert report.frozen_inputs_sha256 == digest(fixture["frozen_inputs"])
    versions = fixture["frozen_inputs"]["versions"]
    assert (versions["taxonomy_sha256"], versions["settings_sha256"]) == (
        digest(DOCUMENTS["taxonomy"]),
        digest(DOCUMENTS["settings"]),
    )


@pytest.mark.parametrize("path", FIXTURES, ids=lambda path: path.stem)
@pytest.mark.parametrize("language", ["en", "fr"])
def test_its_official_and_courtesy_wording_are_rendered_again_the_same(
    path: Path, language: str
) -> None:
    fixture = _fixture(path)
    report = build_report(fixture["frozen_inputs"], TAXONOMY, SETTINGS)

    rendered = render(report, TAXONOMY, SETTINGS, language)

    assert rendered.model_dump(mode="json") == fixture["renderings"][language]
    assert rendered.official is (language == SETTINGS.report_language)


@pytest.mark.parametrize("path", FIXTURES, ids=lambda path: path.stem)
def test_its_signature_still_checks_against_the_key_it_was_signed_with(path: Path) -> None:
    fixture = _fixture(path)
    published = DOCUMENTS["report_keys"]["keys"]
    keys = {
        jwk["kid"]: jwt.PyJWK({k: v for k, v in jwk.items() if k != "retired_at"}).key
        for jwk in published
    }

    checked = check_signature(
        fixture["signature"]["jws"], keys, (), fixture["report_id"], fixture["report_sha256"]
    )

    assert checked == "valid"
    assert fixture["signature"]["key_id"] in keys
