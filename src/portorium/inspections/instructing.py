"""What an inspection tells the officer: the instruction it follows, with every version's reasons.

A version held at its standing (ADR 0015) carries the control its lower versions were given, but
only its own rule hits and signals: amended out of a rule, version 2 does not name the rule that
fired on version 1. So an inspection shows the instruction of the decision it follows (its channel,
its control type and the services that failed) with the reasons of every version up to the one it
is opened on, oldest version first, each once (by ``reason_key``), and a standing last. Each
version's reasons are those of its own officer view, so nothing here depends on the draw either
(ADR 0013).
"""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy.orm import Session

from portorium.decisions.orm import Decision
from portorium.decisions.reasons import Reason, StandingReason
from portorium.decisions.service import DecisionInstruction, instruction
from portorium.inspections import lists
from portorium.inspections.opening import reason_key


def reasons_of(session: Session, decisions: Iterable[Decision]) -> list[Reason]:
    """The reasons of every decision in ``decisions``, by version, each once; a standing last."""
    found: dict[str, Reason] = {}
    for decision in sorted(decisions, key=lambda item: item.declaration_version):
        for reason in instruction(session, decision).reasons:
            found.setdefault(reason_key(reason), reason)
    reasons = list(found.values())
    stands = [reason for reason in reasons if isinstance(reason, StandingReason)]
    return [reason for reason in reasons if not isinstance(reason, StandingReason)] + stands


def covered(session: Session, declaration_id: str, version: int) -> list[Decision]:
    """The declaration's decided versions up to ``version``, the one an inspection is on."""
    decided = lists.decisions_of(session, [declaration_id])[declaration_id]
    return [decision for decision in decided if decision.declaration_version <= version]


def followed(
    session: Session, controlling: Decision, declaration_id: str, version: int
) -> DecisionInstruction:
    """The officer view an inspection on ``version`` of the declaration shows: ``controlling``'s
    instruction, with the reasons of every version up to ``version``."""
    reasons = reasons_of(session, covered(session, declaration_id, version))
    return instruction(session, controlling).model_copy(update={"reasons": reasons})
