"""What an inspection tells the officer: the instruction it follows, with every version's reasons.

A version held at its standing (ADR 0015) carries the control its lower versions were given, but
only its own rule hits and signals: amended out of a rule, version 2 does not name the rule that
fired on version 1. So an inspection shows the instruction of the decision it follows (its channel,
its control type and the services that failed) with the reasons of every version up to the one it
is opened on, oldest version first, each once (by ``reason_key``), and a standing last. Each
version's reasons are those of its own officer view, so nothing here records the draw either: no
baseline, basis, draw or recommendation (ADR 0013).

A reason's values are those of the version that first gave it, which may not be the version the
officer has in front of them. The read responses therefore say, for each reason, that version
(``from_version``) and the key its check is recorded under (``key``). Only reads carry them: the
reasons an inspection stores (by key), a report's frozen inputs and the bodies sent to plugins are
unchanged.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from portorium.decisions.orm import Decision
from portorium.decisions.policy_service import document_of, get_policy
from portorium.decisions.ranks import ChannelRank, channel_rank
from portorium.decisions.reasons import Reason, RuleReason, SignalReason, StandingReason
from portorium.decisions.service import instruction
from portorium.inspections import lists
from portorium.inspections.opening import reason_key


class SeenRuleReason(RuleReason):
    key: str
    """What the reason's check is recorded under, as in ``draft.reason_checks``."""
    from_version: int
    """The declaration version whose decision first gave this reason: its values are that
    version's."""


class SeenSignalReason(SignalReason):
    key: str
    from_version: int


class SeenStandingReason(StandingReason):
    key: str
    from_version: int


SeenReason = Annotated[
    SeenRuleReason | SeenSignalReason | SeenStandingReason, Field(discriminator="kind")
]
_SEEN: dict[str, type[SeenRuleReason | SeenSignalReason | SeenStandingReason]] = {
    "rule": SeenRuleReason,
    "signal": SeenSignalReason,
    "standing": SeenStandingReason,
}


class Instruction(BaseModel):
    """What an inspection of a declaration follows: its controlling decision's outcome, with the
    reasons of every version, each saying the version it came from, and where the channel stands
    in its policy. The officer view, whoever reads it."""

    id: str
    declaration_id: str
    declaration_version: int
    decided_at: datetime
    channel: str
    control_type: str
    reasons: list[SeenReason]
    services_unavailable: list[str]
    """Plugins whose call did not succeed, so the officer knows what was not checked."""
    channel_rank: ChannelRank | None
    """Where the channel stands in the controlling decision's policy, for its colour."""


def seen_reasons(session: Session, decisions: Iterable[Decision]) -> list[tuple[Reason, int]]:
    """The reasons of every decision in ``decisions``, by version, each once with the version that
    first gave it; a standing last."""
    found: dict[str, tuple[Reason, int]] = {}
    for decision in sorted(decisions, key=lambda item: item.declaration_version):
        for reason in instruction(session, decision).reasons:
            found.setdefault(reason_key(reason), (reason, decision.declaration_version))
    seen = list(found.values())
    stands = [item for item in seen if isinstance(item[0], StandingReason)]
    return [item for item in seen if not isinstance(item[0], StandingReason)] + stands


def reasons_of(session: Session, decisions: Iterable[Decision]) -> list[Reason]:
    """The reasons of every decision in ``decisions``, by version, each once; a standing last."""
    return [reason for reason, _ in seen_reasons(session, decisions)]


def covered(session: Session, declaration_id: str, version: int) -> list[Decision]:
    """The declaration's decided versions up to ``version``, the one an inspection is on."""
    decided = lists.decisions_of(session, [declaration_id])[declaration_id]
    return [decision for decision in decided if decision.declaration_version <= version]


def followed(
    session: Session, controlling: Decision, declaration_id: str, version: int
) -> Instruction:
    """The officer view an inspection on ``version`` of the declaration shows: ``controlling``'s
    instruction, with the reasons of every version up to ``version``."""
    shown = instruction(session, controlling)
    policy = document_of(get_policy(session, controlling.policy_version))
    return Instruction(
        **shown.model_dump(exclude={"reasons"}),
        reasons=[
            _SEEN[reason.kind](**reason.model_dump(), key=reason_key(reason), from_version=seen)
            for reason, seen in seen_reasons(session, covered(session, declaration_id, version))
        ],
        channel_rank=channel_rank(shown.channel, policy),
    )
