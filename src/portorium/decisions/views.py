"""Which view of a decision a caller gets (``docs/architecture.md``, "Who sees what").

Each caller gets exactly one view on every route that returns a decision. Officers get the
officer view whatever other roles they hold, so no route shows an officer the random draw (ADR
0013); how a decision was reached is shown only to callers allowed to inspect it; anyone else gets
the outcome.
"""

from __future__ import annotations

from typing import Literal

from sqlalchemy.orm import Session

from portorium.auth.permissions import Permission
from portorium.auth.principal import Principal
from portorium.decisions import service
from portorium.decisions.orm import Decision
from portorium.decisions.service import DecisionInstruction, DecisionOut, DecisionSummary

DecisionView = DecisionInstruction | DecisionOut | DecisionSummary
ViewKind = Literal["officer", "full", "summary"]


def view_kind(principal: Principal) -> ViewKind:
    if principal.has(Permission.DECISIONS_INSTRUCT):
        return "officer"
    if principal.has(Permission.DECISIONS_INSPECT):
        return "full"
    return "summary"


def decision_view(session: Session, decision: Decision, principal: Principal) -> DecisionView:
    kind = view_kind(principal)
    if kind == "officer":
        return service.instruction(session, decision)
    if kind == "full":
        return DecisionOut.model_validate(decision)
    return DecisionSummary.model_validate(decision)
