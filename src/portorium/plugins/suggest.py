"""Ask the text-to-finding plugin for candidate findings: contract version 1 (P9).

An ``assistant`` that declares the ``text_to_findings`` capability answers
``POST {base_url}/v1/findings/suggest``. The core calls it with a service token, as it calls
signal providers, sends the officer's sentence, the findings list the inspection was opened with
and a little context, and gets back at most four candidates. See ``docs/plugins.md``.

Like a signal provider, the plugin is someone else's service, so every way it can misbehave ends
in a call record with a status, never in an exception. This module checks only the shape of the
answer; whether a candidate fits the findings list is the inspection's to say
(``portorium.inspections.suggestions``).
"""

from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass
from typing import Annotated, Literal, cast, get_args

import httpx
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StrictInt,
    StrictStr,
    StringConstraints,
    TypeAdapter,
    ValidationError,
)

from portorium.localized import SingleLine, bounded
from portorium.plugins.client import CallFailure, CallStatus, post
from portorium.plugins.contract import (
    CONTRACT_VERSION,
    PluginManifest,
    ProposedField,
    ProposedType,
    ProposedValue,
    Score,
)

logger = logging.getLogger(__name__)

SUGGEST_PATH = "/v1/findings/suggest"
MAX_CANDIDATES = 4
Source = Literal["model", "heuristic"]
ContractFallback = Literal[
    "no_model_configured", "timeout", "refusal", "model_error", "invalid_model_output", "busy"
]
"""Why the plugin's heuristic answered instead of its model, as contract version 1 lists them."""
FallbackReason = ContractFallback | Literal["other"]
"""As recorded: ``other`` stands for a reason this core does not know yet."""
_CONTRACT_FALLBACKS = frozenset(get_args(ContractFallback))
MAX_FALLBACK_DETAIL = 64
_DETAIL: TypeAdapter[str] = TypeAdapter(Annotated[str, bounded(MAX_FALLBACK_DETAIL), SingleLine])
_CONTRACT_ERROR = "The response did not match the text-to-finding contract."
_TIMED_OUT = "The plugin did not answer in time."


MAX_MATCHED_TERMS = 20
MAX_TERM_LENGTH = 200
MAX_PREFILLED = 40


class CandidateIn(BaseModel):
    """One candidate as the plugin sends it, before the findings list is applied to it.

    A candidate that does not have this shape (no type, a confidence outside 0 to 1, a pre-fill
    that is neither a string nor a number, a matched term that is not a string) is dropped on its
    own; the others are kept.
    """

    model_config = ConfigDict(frozen=True, extra="ignore")

    type: ProposedType
    confidence: Score
    matched_terms: list[StrictStr] = Field(default_factory=list)
    """Checked term by term later: the first ``MAX_MATCHED_TERMS`` are kept if they are plain
    text of at most ``MAX_TERM_LENGTH`` characters, and the rest is noted, never the candidate."""
    prefill: dict[ProposedField, ProposedValue] = Field(
        default_factory=dict, max_length=MAX_PREFILLED
    )
    line_no: StrictInt | None = None


class SuggestAnswer(BaseModel):
    """What the plugin answers. Unknown fields are ignored, so the plugin can add information
    without breaking an older core. Each candidate is checked on its own, later: one that does
    not fit is dropped, never the answer."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    contract_version: Literal["1"] = CONTRACT_VERSION
    source: Source
    model_version: Annotated[str, StringConstraints(min_length=1, max_length=120)]
    fallback_reason: StrictStr | None = None
    """Read with ``fallback_of``: a reason this core does not know is kept, as ``other``, so a
    plugin can add one (``busy`` came later) without losing its answers."""
    candidates: list[JsonValue] = Field(max_length=MAX_CANDIDATES)


def fallback_of(given: str | None) -> tuple[FallbackReason | None, str | None]:
    """The fallback reason to record, and what the plugin gave when the contract does not know
    it: at most ``MAX_FALLBACK_DETAIL`` characters of plain text, else nothing."""
    if given is None:
        return None, None
    if given in _CONTRACT_FALLBACKS:
        return cast(ContractFallback, given), None
    try:
        return "other", _DETAIL.validate_python(given[:MAX_FALLBACK_DETAIL])
    except ValidationError:
        return "other", None


@dataclass(frozen=True, slots=True)
class SuggestionCall:
    """What happened when the plugin was asked."""

    status: CallStatus
    duration_ms: int
    answer: SuggestAnswer | None = None
    error: str | None = None


def _exchange(
    http: httpx.Client, manifest: PluginManifest, body: bytes, token: str
) -> SuggestAnswer:
    raw = post(http, manifest, SUGGEST_PATH, body, token)
    try:
        return SuggestAnswer.model_validate_json(raw)
    except ValidationError:
        raise CallFailure("invalid_response", _CONTRACT_ERROR) from None


def ask_for_suggestions(
    http: httpx.Client, manifest: PluginManifest, body: bytes, token: str
) -> SuggestionCall:
    """Send ``body`` with ``token`` and wait no longer than the manifest's ``timeout_ms`` for the
    whole call: the HTTP client's timeouts apply to each read, so a plugin that trickles its
    answer is cut short here. A call still running is abandoned, not awaited."""
    started = time.monotonic()

    def record(
        status: CallStatus, answer: SuggestAnswer | None = None, error: str | None = None
    ) -> SuggestionCall:
        return SuggestionCall(status, int((time.monotonic() - started) * 1000), answer, error)

    pool = ThreadPoolExecutor(max_workers=1)
    try:
        future = pool.submit(_exchange, http, manifest, body, token)
        answer = future.result(timeout=manifest.timeout_ms / 1000)
    except FutureTimeout:
        return record("timeout", error=_TIMED_OUT)
    except CallFailure as failure:
        return record(failure.status, error=failure.error)
    except Exception as error:
        # Whatever went wrong belongs to this call, not to the inspection.
        logger.warning(
            "plugin_call_failed", extra={"plugin_id": manifest.id, "reason": type(error).__name__}
        )
        return record("error", error=type(error).__name__)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return record("ok", answer=answer)
