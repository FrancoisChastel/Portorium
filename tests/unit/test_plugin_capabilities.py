"""A manifest may declare capabilities: services the core calls besides signals (P9).

``text_to_findings`` is the only one. It is declared by an ``assistant``, which the core then
calls with a service token; no other kind may declare a capability. A manifest without one is
stored exactly as before capabilities existed.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from portorium.plugins.contract import Capability, PluginKind, PluginManifest
from tests.support import manifest_payload

EXAMPLE = Path(__file__).parents[2] / "examples" / "manifests" / "text-to-finding.json"
SUGGESTER: dict[str, Any] = {
    "id": "text-to-finding",
    "kind": "assistant",
    "signals": [],
    "base_url": "http://text-to-finding.test",
    "capabilities": ["text_to_findings"],
}


def test_an_assistant_may_declare_text_to_findings() -> None:
    manifest = PluginManifest.model_validate(manifest_payload(**SUGGESTER))

    assert manifest.capabilities == [Capability.TEXT_TO_FINDINGS]
    assert manifest.model_dump(mode="json")["capabilities"] == ["text_to_findings"]


def test_the_example_manifest_of_the_text_to_finding_plugin_is_accepted() -> None:
    manifest = PluginManifest.model_validate_json(EXAMPLE.read_text(encoding="utf-8"))

    assert (manifest.id, manifest.kind, manifest.capabilities) == (
        "text-to-finding",
        PluginKind.ASSISTANT,
        [Capability.TEXT_TO_FINDINGS],
    )
    assert manifest.timeout_ms == 12_000


@pytest.mark.parametrize(
    "overrides",
    [
        {"kind": "signal_provider", "signals": ["p_fraud"]},
        {"kind": "connector", "signals": []},
    ],
    ids=["signal-provider", "connector"],
)
def test_only_an_assistant_may_declare_a_capability(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError, match="only an assistant may declare capabilities"):
        PluginManifest.model_validate(manifest_payload(**(SUGGESTER | overrides)))


@pytest.mark.parametrize(
    "capabilities",
    [["text_to_finding"], ["chat"], ["text_to_findings", "text_to_findings"], "text_to_findings"],
    ids=["misspelt", "unknown", "twice", "not-a-list"],
)
def test_an_unknown_or_repeated_capability_is_refused(capabilities: Any) -> None:
    with pytest.raises(ValidationError):
        PluginManifest.model_validate(
            manifest_payload(**(SUGGESTER | {"capabilities": capabilities}))
        )


def test_a_manifest_without_capabilities_is_stored_as_before() -> None:
    plain = PluginManifest.model_validate(manifest_payload())
    empty = PluginManifest.model_validate(manifest_payload(capabilities=[]))

    assert "capabilities" not in plain.model_dump(mode="json")
    assert plain.model_dump(mode="json") == empty.model_dump(mode="json")
    assert "capabilities" not in json.loads(plain.model_dump_json())
