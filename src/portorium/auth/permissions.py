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
has only the first, so it cannot probe the rules or the random control group.
``decisions:instruct`` gives officers their own view: the outcome, the reasons and
the services that failed, but nothing that tells a random check apart (ADR 0013).
It takes precedence over ``decisions:inspect``, whatever other roles an officer holds.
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


def permissions_for(roles: Iterable[str]) -> frozenset[Permission]:
    """Union of the roles' permissions. A role that is not in the table grants nothing."""
    granted: frozenset[Permission] = frozenset()
    for role in roles:
        granted |= ROLE_PERMISSIONS.get(role, frozenset())
    return granted
