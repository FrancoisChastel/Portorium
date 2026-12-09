"""The static role-to-permission table.

Roles come from the identity provider; what they allow is fixed here, in
code, so a change to it is reviewed like any other change.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from enum import StrEnum
from types import MappingProxyType


class Permission(StrEnum):
    DECISIONS_CREATE = "decisions:create"
    DECISIONS_READ = "decisions:read"
    DECISIONS_INSPECT = "decisions:inspect"
    DECISIONS_INSTRUCT = "decisions:instruct"
    DECISIONS_VERIFY = "decisions:verify"
    RULES_READ = "rules:read"
    RULES_WRITE = "rules:write"
    RULES_APPROVE = "rules:approve"
    RULES_PAUSE = "rules:pause"
    POLICIES_READ = "policies:read"
    POLICIES_WRITE = "policies:write"
    POLICIES_APPROVE = "policies:approve"
    PLUGINS_READ = "plugins:read"
    PLUGINS_MANAGE = "plugins:manage"
    PLUGINS_USE = "plugins:use"
    AUDIT_READ = "audit:read"
    OUTCOMES_READ = "outcomes:read"
    OUTCOMES_RECORD = "outcomes:record"
    TAXONOMY_WRITE = "taxonomy:write"
    TAXONOMY_APPROVE = "taxonomy:approve"
    SETTINGS_READ = "settings:read"
    SETTINGS_MANAGE = "settings:manage"
    SETTINGS_APPROVE = "settings:approve"


_P = Permission

ROLE_PERMISSIONS: Mapping[str, frozenset[Permission]] = MappingProxyType(
    {
        "integrator": frozenset({_P.DECISIONS_CREATE, _P.DECISIONS_READ}),
        "verifier": frozenset(
            {
                _P.DECISIONS_READ,
                _P.DECISIONS_INSTRUCT,
                _P.PLUGINS_READ,
                _P.PLUGINS_USE,
                _P.OUTCOMES_READ,
                _P.OUTCOMES_RECORD,
                _P.SETTINGS_READ,
            }
        ),
        "rule_author": frozenset(
            {
                _P.RULES_READ,
                _P.RULES_WRITE,
                _P.POLICIES_READ,
                _P.DECISIONS_READ,
                _P.DECISIONS_INSPECT,
                _P.PLUGINS_READ,
                _P.PLUGINS_USE,
                _P.OUTCOMES_READ,
                _P.SETTINGS_READ,
            }
        ),
        "rule_approver": frozenset(
            {
                _P.RULES_READ,
                _P.RULES_APPROVE,
                _P.RULES_PAUSE,
                _P.POLICIES_READ,
                _P.DECISIONS_READ,
                _P.DECISIONS_INSPECT,
                _P.PLUGINS_READ,
                _P.PLUGINS_USE,
                _P.OUTCOMES_READ,
                _P.SETTINGS_READ,
            }
        ),
        "risk_admin": frozenset(
            {
                _P.RULES_READ,
                _P.RULES_PAUSE,
                _P.POLICIES_READ,
                _P.POLICIES_WRITE,
                _P.POLICIES_APPROVE,
                _P.PLUGINS_READ,
                _P.PLUGINS_MANAGE,
                _P.PLUGINS_USE,
                _P.DECISIONS_READ,
                _P.DECISIONS_INSPECT,
                _P.DECISIONS_VERIFY,
                _P.AUDIT_READ,
                _P.OUTCOMES_READ,
                _P.TAXONOMY_WRITE,
                _P.TAXONOMY_APPROVE,
                _P.SETTINGS_READ,
                _P.SETTINGS_MANAGE,
                _P.SETTINGS_APPROVE,
            }
        ),
        "auditor": frozenset(
            {
                _P.RULES_READ,
                _P.POLICIES_READ,
                _P.DECISIONS_READ,
                _P.DECISIONS_INSPECT,
                _P.DECISIONS_VERIFY,
                _P.PLUGINS_READ,
                _P.AUDIT_READ,
                _P.OUTCOMES_READ,
                _P.SETTINGS_READ,
            }
        ),
    }
)
"""``decisions:read`` shows a decision's outcome; ``decisions:inspect`` also shows
how it was reached. The integrator, which can submit any declaration it likes,
has only the first, so it never sees which rule fired or the draw; the outcome of a
declaration nothing else raises still follows the draw (ADR 0014).
``decisions:instruct`` gives officers their own view: the outcome, the reasons and
the services that failed, but nothing that tells a random check apart (ADR 0013).
It cannot be held with a permission that reveals or shapes the draw
(``REVEALS_OR_SHAPES_THE_DRAW``), and it takes precedence over ``decisions:inspect``.
``outcomes:read`` reads the finding taxonomy, the vocabulary of inspection outcomes, and
inspections. ``outcomes:record`` opens, takes over and writes inspections: officers only, and
never through a delegated token.
``settings:read`` reads the deployment settings: languages, labels and checklists."""

DELEGATED_PERMISSIONS: frozenset[Permission] = frozenset(
    {
        _P.DECISIONS_READ,
        _P.DECISIONS_INSPECT,
        _P.RULES_READ,
        _P.POLICIES_READ,
        _P.OUTCOMES_READ,
        _P.SETTINGS_READ,
        _P.DECISIONS_INSTRUCT,
    }
)
"""The most a token delegated to a plugin can do, whatever the user's roles."""


REVEALS_OR_SHAPES_THE_DRAW: frozenset[Permission] = frozenset(
    {
        _P.DECISIONS_CREATE,
        _P.DECISIONS_INSPECT,
        _P.DECISIONS_VERIFY,
        _P.RULES_READ,
        _P.RULES_WRITE,
        _P.RULES_APPROVE,
        _P.RULES_PAUSE,
        _P.POLICIES_READ,
        _P.POLICIES_WRITE,
        _P.POLICIES_APPROVE,
        _P.AUDIT_READ,
    }
)
"""What tells apart the random checks the officer view hides, or sets how they are drawn (ADR
0014). No one may hold any of these together with ``decisions:instruct``.

- ``decisions:create``: a decision for a declaration the caller made up, or a new version of a
  real one, is controlled with no reason exactly when the draw selects its id.
- ``decisions:inspect``: the full view, with the draw itself, on any route that checks only it.
- ``decisions:verify``: verification replays a decision and reports what it stored.
- ``rules:*``: reading, writing, approving or pausing a rule version returns it, and a reason's
  rule version gives its recommendation.
- ``policies:*``: reading, writing or approving a policy returns it, and the policy sets the
  random outcome and the rates.
- ``audit:read``: the audit entry of a decision records its baseline.

Nothing else returns rule or policy content, the full view, the audit log, verification or a
decision for a declaration the caller chose."""


def permissions_for(roles: Iterable[str]) -> frozenset[Permission]:
    """Union of the roles' permissions. A role that is not in the table grants nothing."""
    granted: frozenset[Permission] = frozenset()
    for role in roles:
        granted |= ROLE_PERMISSIONS.get(role, frozenset())
    return granted


def conflicting_permissions(granted: frozenset[Permission]) -> frozenset[Permission]:
    """The permissions in ``granted`` that may not be held together: ``decisions:instruct`` and
    each one that reveals or shapes the draw. Empty when there is no conflict."""
    revealing = granted & REVEALS_OR_SHAPES_THE_DRAW
    if _P.DECISIONS_INSTRUCT not in granted or not revealing:
        return frozenset()
    return revealing | {_P.DECISIONS_INSTRUCT}


def conflicting_roles(roles: frozenset[str]) -> frozenset[str]:
    """The roles that grant a permission in conflict. Empty when the roles may be held together,
    so a role is judged by what it grants, never by its name."""
    conflict = conflicting_permissions(permissions_for(roles))
    return frozenset(role for role in roles if ROLE_PERMISSIONS.get(role, frozenset()) & conflict)
