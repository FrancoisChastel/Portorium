"""Reports signed by an earlier release must still be built the same, to the byte.

Each ``tests/golden/reports/<scenario>.json`` holds a signed report's frozen inputs, its report
JSON, its hash and its signature, captured by ``tests/golden/capture_reports.py``;
``documents.json`` holds the taxonomy, the settings and the public key they were signed under.
Building every report again with today's code catches any change to the builder, the report's
JSON or canonical hashing that would turn a signed report into a mismatch, before it ships.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jwt
import pytest

from portorium.canonical import digest
from portorium.configuration.document import SettingsDocument
from portorium.outcomes.taxonomy import TaxonomyDocument
from portorium.reports.builder import build_report, report_digest
from portorium.reports.signature import check_signature

REPORTS_DIR = Path(__file__).parents[1] / "golden" / "reports"
DOCUMENTS = json.loads((REPORTS_DIR / "documents.json").read_text(encoding="utf-8"))
FIXTURES = sorted(path for path in REPORTS_DIR.glob("*.json") if path.name != "documents.json")


def _fixture(path: Path) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return loaded


def test_there_is_a_fixture_for_every_kind_of_report() -> None:
    fixtures = [_fixture(path) for path in FIXTURES]

    assert {fixture["scenario"] for fixture in fixtures} == {
        "nothing-found",
        "irregularity",
        "inconclusive",
        "revision",
    }
    assert {fixture["report"]["result"]["code"] for fixture in fixtures} == {
        "compliant",
        "irregularity",
        "inconclusive",
    }


@pytest.mark.parametrize("path", FIXTURES, ids=lambda path: path.stem)
def test_a_signed_report_is_built_again_to_the_same_json_and_hash(path: Path) -> None:
    fixture = _fixture(path)
    taxonomy = TaxonomyDocument.model_validate(DOCUMENTS["taxonomy"])
    settings = SettingsDocument.model_validate(DOCUMENTS["settings"])

    report = build_report(fixture["frozen_inputs"], taxonomy, settings)

    assert report.stored() == fixture["report"]
    assert report_digest(report) == fixture["report_sha256"]
    assert report.frozen_inputs_sha256 == digest(fixture["frozen_inputs"])


@pytest.mark.parametrize("path", FIXTURES, ids=lambda path: path.stem)
def test_its_signature_still_checks_against_the_key_it_was_signed_with(path: Path) -> None:
    fixture = _fixture(path)
    keys = {jwk["kid"]: jwt.PyJWK(jwk).key for jwk in DOCUMENTS["jwks"]["keys"]}

    checked = check_signature(
        fixture["signature"]["jws"], keys, fixture["report_id"], fixture["report_sha256"]
    )

    assert checked == "valid"
    assert fixture["signature"]["key_id"] in keys
