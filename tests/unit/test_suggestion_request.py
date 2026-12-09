"""The request body the core sends the text-to-finding plugin: UTF-8 JSON within the plugin's
2 MiB cap, and reasons within the plugin's limits (P9 review)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from portorium.canonical import digest
from portorium.decisions.reasons import Reason, RuleReason, SignalReason
from portorium.declarations.models import Declaration
from portorium.inspections import suggestions
from portorium.inspections.suggestions import (
    MAX_REASON_TEXT,
    MAX_REASONS,
    MAX_REQUEST_BYTES,
    TRIMMED_LINES,
    request_body,
)
from portorium.outcomes.taxonomy import TaxonomyDocument
from tests.factories import declaration, line, taxonomy_payload

EXAMPLE = Path(__file__).parents[2] / "examples" / "taxonomy" / "findings-v1.json"
ACCENTED = "Chaussures en cuir, d" + chr(0xE9) + "cor" + chr(0xE9) + "es "
"""French text with accents, written without non-ASCII characters in this file."""


def _snapshot(lines: int, description: str = "Leather footwear") -> Declaration:
    return declaration(line_items=[line(n, description=description) for n in range(1, lines + 1)])


def _body(snapshot: Declaration, document: Any = None, reasons: Any = ()) -> dict[str, Any] | None:
    raw = request_body("req-1", "x", "fr", (1, document or taxonomy_payload()), snapshot, reasons)
    return None if raw is None else json.loads(raw)


def test_the_request_is_utf8_json_and_the_hash_is_still_the_cores_digest() -> None:
    document = taxonomy_payload()

    raw = request_body("req-1", "x", "fr", (1, document), _snapshot(1, ACCENTED * 3), [])

    assert raw is not None
    assert chr(0xE9).encode("utf-8") in raw
    assert b"\\u00e9" not in raw
    sent = json.loads(raw.decode("utf-8"))["findings_list"]
    assert sent["sha256"] == digest(document) == digest(sent["document"])


def test_the_cap_is_the_plugins_two_mebibytes() -> None:
    assert MAX_REQUEST_BYTES == 2 * 1024 * 1024
    assert (TRIMMED_LINES, MAX_REASONS, MAX_REASON_TEXT) == (20, 100, 200)


def test_a_large_realistic_declaration_is_sent_whole_with_the_example_list() -> None:
    document = TaxonomyDocument.model_validate_json(EXAMPLE.read_text(encoding="utf-8"))
    stored = document.model_dump(mode="json")
    snapshot = _snapshot(999, (ACCENTED * 20)[:400])

    raw = request_body("req-1", "x", "fr", (1, stored), snapshot, [])

    assert raw is not None
    assert len(json.loads(raw)["context"]["lines"]) == 999
    assert len(raw) < MAX_REQUEST_BYTES


def test_a_context_too_large_is_sent_with_its_first_twenty_lines(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    snapshot = _snapshot(30, "y" * 1000)
    whole = len(request_body("r", "x", "fr", (1, taxonomy_payload()), snapshot, []) or b"")
    monkeypatch.setattr(suggestions, "MAX_REQUEST_BYTES", whole - 1)

    body = _body(snapshot)

    assert body is not None
    assert [item["line_no"] for item in body["context"]["lines"]] == list(range(1, 21))


def test_a_request_too_large_even_with_twenty_lines_is_not_built(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(suggestions, "MAX_REQUEST_BYTES", 1000)

    assert _body(_snapshot(1)) is None


def test_reasons_are_bounded_as_the_plugin_reads_them_in_the_officer_views_order() -> None:
    reasons: list[Reason] = [
        RuleReason(rule_id=f"R-{n}", version=1, title=f"Rule {n}", triggers=[]) for n in range(150)
    ]
    long_title = RuleReason(rule_id="R-x", version=1, title="T" * 300, triggers=[])
    signal = SignalReason(signal="p." + "s" * 250, plugin_id="p", score=0.9)

    sent = _body(_snapshot(1), reasons=[long_title, signal, *reasons])

    assert sent is not None
    context = sent["context"]["reasons"]
    assert len(context) == 100
    assert context[0] == {"kind": "rule", "title": "T" * 200}
    assert context[1] == {"kind": "signal", "signal": ("p." + "s" * 250)[:200]}
    assert [reason["title"] for reason in context[2:4]] == ["Rule 0", "Rule 1"]
