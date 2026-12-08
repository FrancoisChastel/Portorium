"""Canonical JSON and its SHA-256, shared by the audit log and the decision index.

Pure: no database, no clock, no state.
"""

from __future__ import annotations

import hashlib
import json


def canonical_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def digest(value: object) -> str:
    """SHA-256 of a JSON value in canonical form.

    Recorded in audit details to tie an entry to the exact content it was
    about, without copying that content into the log.
    """
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()
