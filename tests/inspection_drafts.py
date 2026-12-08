"""Inspection drafts built from events, the way the service builds them, without a database.

``Draft`` holds a sealed chain of events for one inspection. ``write`` sends it a command as a
client would, through ``decide`` and the reducer, and appends the event the server would store.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import TypeAdapter

from portorium.inspections.chain import GENESIS_HASH
from portorium.inspections.commands import Command, Context, decide
from portorium.inspections.events import Event, Opened, Payload, seal
from portorium.inspections.reducer import apply, fold
from portorium.inspections.state import InspectionState
from tests.factories import declaration, document, line, policy, settings, taxonomy

T0 = datetime(2026, 6, 15, 10, 0, tzinfo=UTC)
OFFICER = "officer-flo"
OTHER_OFFICER = "officer-gus"
RULE_REASON = "rule:R-0000000001@1"
SIGNAL_REASON = "signal:ml-scorer.p_fraud"
COMMANDS: TypeAdapter[Command] = TypeAdapter(Command)


def opened(**overrides: Any) -> Opened:
    base: dict[str, Any] = {
        "decision_id": "00000000-0000-0000-0000-000000000001",
        "controlling_decision_id": "00000000-0000-0000-0000-000000000001",
        "opening": {"via": "next"},
        "declaration_id": "D-2026-000001",
        "declaration_version": 1,
        "office": "NBO",
        "control_type": "physical",
        "taxonomy_version": 1,
        "settings_version": 1,
        "policy_version": 1,
        "reasons": [RULE_REASON, SIGNAL_REASON],
        "checklist": ["packages", "seals"],
        "proposals": [],
        "dropped": [],
    }
    return Opened.model_validate(base | overrides)


def context(**snapshot: Any) -> Context:
    """Two declared lines and two documents; the test taxonomy, settings and policy."""
    subject = {
        "line_items": [line(1), line(2, customs_value="2000", quantity=None)],
        "documents": [document(), document(kind="packing_list", number="PL-1")],
    }
    return Context(
        snapshot=declaration(**(subject | snapshot)),
        taxonomy=taxonomy(),
        settings=settings(),
        policy=policy(),
    )


@dataclass
class Draft:
    inspection_id: str = "I-1"
    events: list[Event] = field(default_factory=list)

    @classmethod
    def opened(cls, actor: str = OFFICER, **overrides: Any) -> Draft:
        return cls().add(opened(**overrides), actor=actor)

    def add(self, payload: Payload, actor: str = OFFICER, minutes: float = 0) -> Draft:
        """Append ``payload`` as the next event, ``minutes`` after the opening."""
        previous = self.events[-1].hash if self.events else GENESIS_HASH
        at = T0 + timedelta(minutes=minutes)
        event = seal(self.inspection_id, len(self.events) + 1, payload, actor, at, previous)
        apply(self.state if self.events else None, event)
        self.events.append(event)
        return self

    @property
    def state(self) -> InspectionState:
        return fold(self.events)


def write(
    draft: Draft,
    command: dict[str, Any],
    on: Context | None = None,
    actor: str = OFFICER,
    minutes: float = 0,
) -> Draft:
    """Send ``command`` as a client would; the event the server would store is appended."""
    payload = decide(draft.state, COMMANDS.validate_python(command), on or context())
    return draft.add(payload, actor=actor, minutes=minutes)
