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
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from portorium.declarations.models import Declaration

CONTRACT_VERSION: Literal["1"] = "1"
SIGNALS_PATH = "/v1/signals"

PluginId = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]{1,62}$")]
SignalLocalName = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,62}$")]
Score = Annotated[float, Field(ge=0.0, le=1.0)]
SEMANTIC_VERSION = r"^[0-9]+\.[0-9]+\.[0-9]+([-+][0-9A-Za-z.-]+)?$"
"""ASCII digits only: ``\\d`` would also match other scripts' digits."""


class PluginKind(StrEnum):
    SIGNAL_PROVIDER = "signal_provider"
    ASSISTANT = "assistant"
    CONNECTOR = "connector"


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class PluginManifest(_Strict):
    id: PluginId
    name: Annotated[str, StringConstraints(min_length=1, max_length=120)]
    version: Annotated[str, StringConstraints(pattern=SEMANTIC_VERSION)]
    kind: PluginKind
    base_url: AnyHttpUrl
    contract_version: Literal["1"] = CONTRACT_VERSION
    description: Annotated[str, StringConstraints(max_length=1000)] = ""
    license: Annotated[str, StringConstraints(max_length=64)] | None = None
    signals: list[SignalLocalName] = Field(default_factory=list, max_length=32)
    """Signals a ``signal_provider`` emits. The policy refers to ``<id>.<signal>``."""
    timeout_ms: int = Field(default=2000, ge=100, le=30_000)
    health_path: Annotated[str, StringConstraints(pattern=r"^/[A-Za-z0-9/_.-]*$")] = "/health"

    @model_validator(mode="after")
    def _signals_match_kind(self) -> PluginManifest:
        if self.kind is PluginKind.SIGNAL_PROVIDER and not self.signals:
            raise ValueError("a signal_provider must declare at least one signal")
        if self.kind is not PluginKind.SIGNAL_PROVIDER and self.signals:
            raise ValueError("only a signal_provider may declare signals")
        if len(self.signals) != len(set(self.signals)):
            raise ValueError("signals must not contain duplicates")
        return self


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


class SignalResponse(BaseModel):
    """Returned by a signal provider. Unknown fields are ignored, so a plugin
    can add information without breaking older cores."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    contract_version: Literal["1"] = CONTRACT_VERSION
    model_version: Annotated[str, StringConstraints(min_length=1, max_length=120)]
    signals: list[Signal] = Field(max_length=32)
