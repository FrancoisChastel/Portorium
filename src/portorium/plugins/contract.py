"""The plugin contract, version 1.

A plugin is a separate service, in any language, under any licence. It joins a
deployment by registering a manifest; the core then talks to it over HTTP with
a short-lived token it signs itself. See ``docs/plugins.md``.

Three kinds exist:

* ``signal_provider`` — scores a declaration during a decision (ML models,
  documentary control, classification or valuation checks);
* ``assistant`` — a conversational service the user reaches with a token
  delegated by the core (legal research, data analysis);
* ``connector`` — bridges a declaration system to the core's API.

An ``assistant`` may also declare capabilities: services the core itself calls, with a service
token. ``text_to_findings`` is the only one (``portorium.plugins.suggest``).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    AnyHttpUrl,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    SerializerFunctionWrapHandler,
    StrictFloat,
    StrictInt,
    StrictStr,
    StringConstraints,
    TypeAdapter,
    ValidationError,
    model_serializer,
    model_validator,
)

from portorium.declarations.models import MAX_LINE_ITEMS, Declaration

CONTRACT_VERSION: Literal["1"] = "1"
SIGNALS_PATH = "/v1/signals"

PluginId = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]{1,62}$")]
SignalLocalName = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,62}$")]
MAX_PREFILLED_NUMBER = 10**15
"""Pre-filled numbers stay within this, where every float a JSON store keeps is still exact."""


def _unsigned_zero(value: float) -> float:
    """``-0.0`` is ``0.0``: the two compare equal, and a JSON store may keep only one."""
    return value + 0.0


Score = Annotated[float, Field(ge=0.0, le=1.0, allow_inf_nan=False), AfterValidator(_unsigned_zero)]


class PluginKind(StrEnum):
    SIGNAL_PROVIDER = "signal_provider"
    ASSISTANT = "assistant"
    CONNECTOR = "connector"


class Capability(StrEnum):
    TEXT_TO_FINDINGS = "text_to_findings"
    """Proposes findings from an officer's sentence: ``POST {base_url}/v1/findings/suggest``."""


MAX_CAPABILITIES = 8


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class PluginManifest(_Strict):
    id: PluginId
    name: Annotated[str, StringConstraints(min_length=1, max_length=120)]
    version: Annotated[str, StringConstraints(pattern=r"^\d+\.\d+\.\d+([-+][0-9A-Za-z.-]+)?$")]
    kind: PluginKind
    base_url: AnyHttpUrl
    contract_version: Literal["1"] = CONTRACT_VERSION
    description: Annotated[str, StringConstraints(max_length=1000)] = ""
    license: Annotated[str, StringConstraints(max_length=64)] | None = None
    signals: list[SignalLocalName] = Field(default_factory=list, max_length=32)
    """Signals a ``signal_provider`` emits. The policy refers to ``<id>.<signal>``."""
    timeout_ms: int = Field(default=2000, ge=100, le=30_000)
    health_path: Annotated[str, StringConstraints(pattern=r"^/[A-Za-z0-9/_.-]*$")] = "/health"
    capabilities: list[Capability] = Field(default_factory=list, max_length=MAX_CAPABILITIES)
    """Services of an ``assistant`` that the core calls with a service token."""

    @model_validator(mode="after")
    def _fits_its_kind(self) -> PluginManifest:
        if self.kind is PluginKind.SIGNAL_PROVIDER and not self.signals:
            raise ValueError("a signal_provider must declare at least one signal")
        if self.kind is not PluginKind.SIGNAL_PROVIDER and self.signals:
            raise ValueError("only a signal_provider may declare signals")
        if len(self.signals) != len(set(self.signals)):
            raise ValueError("signals must not contain duplicates")
        if self.capabilities and self.kind is not PluginKind.ASSISTANT:
            raise ValueError("only an assistant may declare capabilities")
        if len(self.capabilities) != len(set(self.capabilities)):
            raise ValueError("capabilities must not contain duplicates")
        return self

    @model_serializer(mode="wrap")
    def _without_empty_capabilities(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """A manifest without capabilities is stored, and hashed, exactly as before they existed."""
        stored: dict[str, Any] = handler(self)
        if stored.get("capabilities") == []:
            stored.pop("capabilities")
        return stored


class SignalRequest(_Strict):
    """Sent by the core to ``POST {base_url}/v1/signals``."""

    contract_version: Literal["1"] = CONTRACT_VERSION
    request_id: str
    declaration: Declaration


class Explanation(BaseModel):
    """One human-readable reason behind a score."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    label: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    detail: Annotated[str, StringConstraints(max_length=1000)] = ""


class Signal(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    name: SignalLocalName
    score: Score
    summary: Annotated[str, StringConstraints(max_length=1000)] = ""
    explanations: list[Explanation] = Field(default_factory=list, max_length=20)


MAX_PROPOSED_FINDINGS = 20
_PRINTABLE = r"^[\x21-\x7E]{1,%d}$"
ProposedType = Annotated[str, StringConstraints(pattern=_PRINTABLE % 32)]
"""Printable ASCII; whether it names a finding type is checked when an inspection opens."""
ProposedField = Annotated[str, StringConstraints(pattern=_PRINTABLE % 64)]
ProposedValue = (
    Annotated[StrictStr, StringConstraints(max_length=2000)]
    | Annotated[StrictInt, Field(ge=-MAX_PREFILLED_NUMBER, le=MAX_PREFILLED_NUMBER)]
    | Annotated[
        StrictFloat,
        Field(ge=-MAX_PREFILLED_NUMBER, le=MAX_PREFILLED_NUMBER, allow_inf_nan=False),
        AfterValidator(_unsigned_zero),
    ]
)
"""A string, or a number within plus or minus ``MAX_PREFILLED_NUMBER``."""


class ProposedFinding(BaseModel):
    """A finding a signal provider proposes for the inspection of this declaration.

    It is advice: an officer confirms or rejects it when the declaration is inspected. The type
    and the pre-filled values are checked against the finding taxonomy in force then; what does
    not fit is dropped and recorded (``docs/inspections.md``).
    """

    model_config = ConfigDict(frozen=True, extra="ignore")

    type: ProposedType
    prefill: dict[ProposedField, ProposedValue] = Field(default_factory=dict, max_length=40)
    line_no: int | None = Field(default=None, ge=1, le=MAX_LINE_ITEMS)
    confidence: Score | None = None
    rationale: Annotated[str, StringConstraints(max_length=1000)] = ""


class SignalResponse(BaseModel):
    """Returned by a signal provider. Unknown fields are ignored, so a plugin
    can add information without breaking older cores."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    contract_version: Literal["1"] = CONTRACT_VERSION
    model_version: Annotated[str, StringConstraints(min_length=1, max_length=120)]
    signals: list[Signal] = Field(max_length=32)
    proposed_findings: JsonValue = None
    """Optional, added within contract version 1: a list of ``ProposedFinding``. They are advice,
    checked one by one by ``checked_proposals``: one that does not match is dropped, never the
    answer."""


_PROPOSAL: TypeAdapter[ProposedFinding] = TypeAdapter(ProposedFinding)


@dataclass(frozen=True, slots=True)
class CheckedProposals:
    kept: list[ProposedFinding]
    dropped: int = 0
    problem: str | None = None


def checked_proposals(proposed: JsonValue) -> CheckedProposals:
    """The proposals of an answer that match the contract, at most ``MAX_PROPOSED_FINDINGS``,
    and how many were dropped and why."""
    if proposed is None:
        return CheckedProposals([])
    if not isinstance(proposed, list):
        return CheckedProposals([], 1, "proposed_findings is not a list.")
    kept: list[ProposedFinding] = []
    for item in proposed:
        try:
            kept.append(_PROPOSAL.validate_python(item))
        except ValidationError:
            continue
    malformed = len(proposed) - len(kept)
    if malformed:
        noun = "finding did" if malformed == 1 else "findings did"
        return CheckedProposals(
            kept[:MAX_PROPOSED_FINDINGS],
            malformed + max(len(kept) - MAX_PROPOSED_FINDINGS, 0),
            f"{malformed} proposed {noun} not match the contract.",
        )
    if len(kept) > MAX_PROPOSED_FINDINGS:
        excess = len(kept) - MAX_PROPOSED_FINDINGS
        problem = f"At most {MAX_PROPOSED_FINDINGS} proposed findings are kept."
        return CheckedProposals(kept[:MAX_PROPOSED_FINDINGS], excess, problem)
    return CheckedProposals(kept)
