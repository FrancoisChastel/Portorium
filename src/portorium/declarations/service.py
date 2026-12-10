"""Read a declaration, and search declarations, for the caller who asks.

Nothing here decides what a caller may see: each version comes in the view ``decisions.views``
gives the caller, what to check is the officer view an inspection shows
(``inspections.instructing.followed``), and where an inspection stands follows the waiting list
(``inspections.controlling.inspection_status``). A caller whose token names an office finds only
that office's declarations; another office's is not found, as its inspections are not.
"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy.orm import Session

from portorium.auth.permissions import Permission
from portorium.auth.principal import Principal
from portorium.decisions.orm import Decision
from portorium.decisions.ranks import channel_rank
from portorium.decisions.views import decision_view, view_kind
from portorium.declarations.reads import Search, drafts_of, reported_versions
from portorium.declarations.reads import search as find
from portorium.declarations.views import (
    DeclarationInspection,
    DeclarationOut,
    DeclarationSummary,
    DeclarationVersion,
    Instruction,
)
from portorium.errors import NotFound
from portorium.inspections import controlling, lists
from portorium.inspections.controlling import InspectionStatus, Version
from portorium.inspections.instructing import followed
from portorium.reports.reads import latest_of


def office_of(decision: Decision) -> str:
    return str(decision.declaration.get("office", ""))


def read(session: Session, declaration_id: str, principal: Principal) -> DeclarationOut:
    """The declaration, in what the caller may see. Raises ``NotFound`` when it has no decided
    version, or one lodged at another office than the caller's."""
    decided = lists.decisions_of(session, [declaration_id])[declaration_id]
    if not decided or principal.office not in (None, office_of(decided[-1])):
        raise NotFound(f"Declaration {declaration_id} does not exist.")
    known = lists.policies(session)
    versions = lists.versions(decided, known)
    latest = decided[-1]
    kind = view_kind(principal)
    return DeclarationOut(
        declaration_id=declaration_id,
        office=office_of(latest),
        latest_version=latest.declaration_version,
        view=kind,
        declaration=latest.declaration,
        instruction=None if kind == "summary" else _instruction(session, decided, versions),
        versions=[
            DeclarationVersion(
                version=row.declaration_version,
                decided_at=row.decided_at,
                channel_rank=channel_rank(row.channel, known[row.policy_version]),
                decision=decision_view(session, row, principal),
            )
            for row in reversed(decided)
        ],
        inspection=(
            _inspection(session, declaration_id, versions, principal)
            if principal.has(Permission.OUTCOMES_READ)
            else None
        ),
    )


def _instruction(
    session: Session, decided: Sequence[Decision], versions: Sequence[Version]
) -> Instruction:
    by_id = {row.id: row for row in decided}
    follows = controlling.controlling(versions)
    latest = decided[-1]
    shown = followed(
        session, by_id[follows.decision_id], latest.declaration_id, latest.declaration_version
    )
    return Instruction(**dict(shown), channel_rank=channel_rank(shown.channel, follows.policy))


def _inspection(
    session: Session, declaration_id: str, versions: Sequence[Version], principal: Principal
) -> DeclarationInspection:
    draft = drafts_of(session, [declaration_id]).get(declaration_id)
    reported = reported_versions(session, [declaration_id]).get(declaration_id)
    status, waits = controlling.inspection_status(
        versions, None if draft is None else draft.status, reported
    )
    report = None if reported is None else latest_of(session, declaration_id)
    delegated = principal.delegated_plugin is not None
    return DeclarationInspection(
        status=status,
        waiting_since=None if waits is None else waits.decided_at,
        inspection_id=None if draft is None else draft.id,
        owner=None if draft is None or delegated else draft.owner,
        report_id=None if report is None else report.id,
    )


def search(
    session: Session, asked: Search, principal: Principal
) -> tuple[list[DeclarationSummary], int]:
    """The declarations found, with the outcome an inspection of each follows and, for a caller
    who may read inspections, where it stands."""
    rows, total = find(session, asked)
    ids = [row.declaration_id for row in rows]
    known = lists.policies(session)
    decided = lists.decisions_of(session, ids)
    versions = {one: lists.versions(decided[one], known) for one in ids}
    statuses = _statuses(session, versions) if principal.has(Permission.OUTCOMES_READ) else {}
    return [_summary(row, versions[row.declaration_id], statuses) for row in rows], total


def _statuses(session: Session, versions: dict[str, list[Version]]) -> dict[str, InspectionStatus]:
    drafts = drafts_of(session, list(versions))
    reported = reported_versions(session, list(versions))
    found: dict[str, InspectionStatus] = {}
    for declaration_id, own in versions.items():
        draft = drafts.get(declaration_id)
        drafted = None if draft is None else draft.status
        found[declaration_id] = controlling.inspection_status(
            own, drafted, reported.get(declaration_id)
        )[0]
    return found


def _summary(
    latest: Decision, versions: Sequence[Version], statuses: dict[str, InspectionStatus]
) -> DeclarationSummary:
    follows = controlling.controlling(versions)
    return DeclarationSummary(
        declaration_id=latest.declaration_id,
        latest_version=latest.declaration_version,
        decided_at=latest.decided_at,
        office=office_of(latest),
        channel=follows.channel,
        control_type=follows.control_type,
        channel_rank=channel_rank(follows.channel, follows.policy),
        inspection_status=statuses.get(latest.declaration_id),
    )
