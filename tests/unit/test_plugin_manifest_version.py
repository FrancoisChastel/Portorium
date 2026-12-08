from __future__ import annotations

import pytest
from pydantic import ValidationError

from portorium.plugins.contract import PluginManifest
from tests.support import manifest_payload


@pytest.mark.parametrize("version", ["1.2.0", "0.10.3", "2.0.0-rc.1", "1.0.0+build.7"])
def test_semantic_versions_are_accepted(version: str) -> None:
    manifest = PluginManifest.model_validate(manifest_payload(version=version))

    assert manifest.version == version


def _version(zero: int) -> str:
    """The version 1.2.0 written with the digits of the script whose zero is ``zero``."""
    return ".".join(chr(zero + digit) for digit in (1, 2, 0))


@pytest.mark.parametrize(
    "version",
    [
        _version(0x0660),  # Arabic-Indic digits
        _version(0xFF10),  # full-width digits
    ],
)
def test_version_accepts_only_ascii_digits(version: str) -> None:
    with pytest.raises(ValidationError):
        PluginManifest.model_validate(manifest_payload(version=version))
