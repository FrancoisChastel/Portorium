"""Where readers other than the report builder find values in a signed report's frozen inputs.

Statistics read a few values of every report without building it: the control performed, the
findings, the taxonomy version, how the inspection was opened, its active time and its checklist.
They read them at these paths in the frozen inputs, which report builders 1 and 2 both use. A
report built by any other builder is refused (``readable``), never read at paths it may not have:
a new builder that moves one of them must say so here.
"""

from __future__ import annotations

READABLE_BUILDERS = frozenset({1, 2})
CONTROL_PERFORMED = ("draft", "details", "control_performed")
FINDINGS = ("draft", "findings")
CHECKLIST = ("draft", "checklist")
TAXONOMY_VERSION = ("versions", "taxonomy")
OPENING_VIA = ("opening", "via")
ACTIVE_SECONDS = ("times", "active_seconds")


def readable(builder_version: int) -> bool:
    """Whether a report built by ``builder_version`` keeps its values at these paths."""
    return builder_version in READABLE_BUILDERS
