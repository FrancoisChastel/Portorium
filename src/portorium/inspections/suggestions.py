"""What the core sends the text-to-finding plugin, and what it keeps of the answer (P9).

``suggestion_request`` builds the request from the inspection alone: the officer's text and
locale, the whole findings list the inspection was opened with and its ``document_sha256``, the
snapshot's lines under the names of the canonical ``LineItem``, and the reasons of the officer view
of the controlling decision, each reduced to its kind and its title or signal. Nothing that
depends on the random draw is in the officer view (ADR 0013), and nothing else is sent.

``checked_candidates`` checks each candidate of the answer against that findings list, as
proposals of signal providers are checked when an inspection opens (``fitting``): a candidate of a
type the list does not have, or that does not have the contract's shape, is dropped; so are its
line when the declaration has no such line or the type is not about one, its pre-filled values for
fields the type does not declare or that do not fit, and matched terms that are not plain text.
Everything dropped is noted with the candidate's position.

Pure: values in, values out.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import JsonValue, TypeAdapter, ValidationError

from portorium.canonical import digest
from portorium.decisions.reasons import Reason, RuleReason
from portorium.declarations.models import Declaration
from portorium.inspections.fitting import fitted_line, fitted_prefill
from portorium.inspections.state import (
    SuggestedCandidate,
    SuggestionDrop,
    SuggestionDropReason,
)
from portorium.inspections.values import ShortText
from portorium.outcomes.taxonomy import LINE_NO, FindingType, TaxonomyDocument
from portorium.plugins.contract import CONTRACT_VERSION, ProposedType
from portorium.plugins.suggest import CandidateIn

CONTEXT_LINE_FIELDS: set[str] = {
    "line_no",
    "hs_code",
    "description",
    "customs_value",
    "gross_weight_kg",
    "origin_country",
    "quantity",
    "unit",
}
"""What the plugin is told of each line, by the names of the canonical ``LineItem``."""
_CANDIDATE: TypeAdapter[CandidateIn] = TypeAdapter(CandidateIn)
_TYPE: TypeAdapter[str] = TypeAdapter(ProposedType)
_TERM: TypeAdapter[str] = TypeAdapter(ShortText)


def _reason(reason: Reason) -> dict[str, str]:
    if isinstance(reason, RuleReason):
        return {"kind": "rule", "title": reason.title}
    return {"kind": "signal", "signal": reason.signal}


def suggestion_request(
    request_id: str,
    text: str,
    locale: str,
    findings_list: tuple[int, Mapping[str, Any]],
    snapshot: Declaration,
    reasons: Sequence[Reason],
) -> dict[str, Any]:
    """The body of ``POST /v1/findings/suggest``. ``findings_list`` is the version the inspection
    was opened with and its document as stored, which the hash is computed over."""
    version, document = findings_list
    return {
        "contract_version": CONTRACT_VERSION,
        "request_id": request_id,
        "text": text,
        "locale": locale,
        "findings_list": {"version": version, "sha256": digest(document), "document": document},
        "context": {
            "lines": [
                line.model_dump(mode="json", include=CONTEXT_LINE_FIELDS, exclude_none=True)
                for line in snapshot.line_items
            ],
            "reasons": [_reason(reason) for reason in reasons],
        },
    }


def _named(raw: JsonValue) -> str | None:
    """The type a malformed candidate names, if it names one that can be recorded."""
    if not isinstance(raw, dict):
        return None
    try:
        return _TYPE.validate_python(raw.get("type"))
    except ValidationError:
        return None


def _plain(term: str) -> bool:
    try:
        _TERM.validate_python(term)
    except ValidationError:
        return False
    return True


def _fitted(
    index: int, parsed: CandidateIn, kind: FindingType, lines: set[int]
) -> tuple[SuggestedCandidate, list[SuggestionDrop]]:
    def drop(field: str, reason: SuggestionDropReason) -> SuggestionDrop:
        return SuggestionDrop(index=index, type=kind.code, field=field, reason=reason)

    line_no, line_problem = fitted_line(kind, parsed.line_no, lines)
    losses = [] if line_problem is None else [drop(LINE_NO, line_problem)]
    prefill, lost = fitted_prefill(kind, parsed.prefill)
    losses.extend(drop(name, reason) for name, reason in lost)
    terms = [term for term in parsed.matched_terms if _plain(term)]
    invalid_terms = len(parsed.matched_terms) - len(terms)
    losses.extend(drop("matched_terms", "invalid_value") for _ in range(invalid_terms))
    candidate = SuggestedCandidate(
        type=kind.code,
        confidence=parsed.confidence,
        matched_terms=terms,
        prefill=prefill,
        line_no=line_no,
    )
    return candidate, losses


def checked_candidates(
    answered: Sequence[JsonValue], snapshot: Declaration, taxonomy: TaxonomyDocument
) -> tuple[list[SuggestedCandidate], list[SuggestionDrop]]:
    """The candidates the findings list accepts, in the plugin's order, and what was dropped."""
    kinds = {kind.code: kind for kind in taxonomy.types}
    lines = {line.line_no for line in snapshot.line_items}
    kept: list[SuggestedCandidate] = []
    dropped: list[SuggestionDrop] = []
    for index, raw in enumerate(answered):
        try:
            parsed = _CANDIDATE.validate_python(raw)
        except ValidationError:
            malformed = SuggestionDrop(index=index, type=_named(raw), reason="invalid_candidate")
            dropped.append(malformed)
            continue
        kind = kinds.get(parsed.type)
        if kind is None:
            dropped.append(SuggestionDrop(index=index, type=parsed.type, reason="unknown_type"))
            continue
        candidate, losses = _fitted(index, parsed, kind, lines)
        kept.append(candidate)
        dropped.extend(losses)
    return kept, dropped
