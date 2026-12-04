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


_P = Permission

ROLE_PERMISSIONS: Mapping[str, frozenset[Permission]] = MappingProxyType(
    {
        "integrator": frozenset({_P.DECISIONS_CREATE, _P.DECISIONS_READ}),
        "verifier": frozenset(
            {_P.DECISIONS_READ, _P.DECISIONS_INSPECT, _P.PLUGINS_READ, _P.PLUGINS_USE}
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
            }
        ),
    }
)
"""``decisions:read`` shows a decision's outcome; ``decisions:inspect`` also shows
how it was reached. The integrator, which can submit any declaration it likes,
has only the first, so it cannot probe the rules or the random control group."""

DELEGATED_PERMISSIONS: frozenset[Permission] = frozenset(
    {_P.DECISIONS_READ, _P.DECISIONS_INSPECT, _P.RULES_READ, _P.POLICIES_READ}
)
"""The most a token delegated to a plugin can do, whatever the user's roles."""


def permissions_for(roles: Iterable[str]) -> frozenset[Permission]:
    """Union of the roles' permissions. A role that is not in the table grants nothing."""
    granted: frozenset[Permission] = frozenset()
    for role in roles:
        granted |= ROLE_PERMISSIONS.get(role, frozenset())
    return granted
