"""Roles that may not be held together: the officer's, with any that reveals or shapes the draw.

The officer view hides the random draw (ADR 0013, ADR 0014). Whoever also reads or changes rules
and policies, reads the full view of a decision, the audit log or verification, or obtains a
decision for a declaration they made up can tell the random checks apart. The rule is on
permissions, so a role added later is judged by what it grants, not by its name.
"""

from __future__ import annotations

import logging
from itertools import combinations
from types import MappingProxyType

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from portorium.auth import permissions
from portorium.auth.keys import PlatformKeys
from portorium.auth.permissions import (
    REVEALS_OR_SHAPES_THE_DRAW,
    ROLE_PERMISSIONS,
    Permission,
    conflicting_permissions,
    conflicting_roles,
    permissions_for,
)
from portorium.auth.tokens import TokenVerifier
from portorium.errors import RoleConflict, Unauthenticated
from portorium.settings import Settings
from tests.support import DEV_SECRET, make_settings
from tests.unit.test_tokens import PLUGIN, _dev_token, _enabled, _Jwks, _oidc_settings, _oidc_token

P = Permission
INSTRUCT = P.DECISIONS_INSTRUCT
REVEALING = {
    P.DECISIONS_CREATE,
    P.DECISIONS_INSPECT,
    P.DECISIONS_VERIFY,
    P.RULES_READ,
    P.RULES_WRITE,
    P.RULES_APPROVE,
    P.RULES_PAUSE,
    P.POLICIES_READ,
    P.POLICIES_WRITE,
    P.POLICIES_APPROVE,
    P.AUDIT_READ,
}
"""Restated from the specification, so that changing the rule is a deliberate change here too."""
OFFICERS_MAY_HOLD = {
    P.DECISIONS_READ,
    P.DECISIONS_INSTRUCT,
    P.PLUGINS_READ,
    P.PLUGINS_MANAGE,
    P.PLUGINS_USE,
    P.OUTCOMES_READ,
    P.OUTCOMES_RECORD,
    P.TAXONOMY_WRITE,
    P.TAXONOMY_APPROVE,
    P.SETTINGS_READ,
    P.SETTINGS_MANAGE,
    P.SETTINGS_APPROVE,
}
"""None of these returns rule or policy content, the full view, the audit log, verification or a
decision for a declaration the caller chose."""
INSPECTS = {INSTRUCT, P.RULES_READ, P.POLICIES_READ, P.DECISIONS_INSPECT}
AUDITS = INSPECTS | {P.DECISIONS_VERIFY, P.AUDIT_READ}
MATRIX = {
    ("auditor", "verifier"): AUDITS,
    ("integrator", "verifier"): {INSTRUCT, P.DECISIONS_CREATE},
    ("risk_admin", "verifier"): AUDITS | {P.RULES_PAUSE, P.POLICIES_WRITE, P.POLICIES_APPROVE},
    ("rule_approver", "verifier"): INSPECTS | {P.RULES_APPROVE, P.RULES_PAUSE},
    ("rule_author", "verifier"): INSPECTS | {P.RULES_WRITE},
}
"""Every pair of roles in conflict, with the permissions in conflict: the verifier with every other
role. Any pair without the verifier may be held together."""
PAIRS = list(combinations(sorted(ROLE_PERMISSIONS), 2))


def test_the_permissions_that_reveal_or_shape_the_draw_are_the_specified_ones() -> None:
    assert REVEALS_OR_SHAPES_THE_DRAW == REVEALING


def test_every_permission_is_either_refused_to_officers_or_left_to_them() -> None:
    """A permission added later has to be placed on one side, here and in the rule."""
    assert set(Permission) == REVEALING | OFFICERS_MAY_HOLD
    assert not REVEALING & OFFICERS_MAY_HOLD


@pytest.mark.parametrize("pair", PAIRS, ids="+".join)
def test_conflict_matrix_matches_the_specification(pair: tuple[str, str]) -> None:
    in_conflict = pair in MATRIX

    assert conflicting_permissions(permissions_for(pair)) == MATRIX.get(pair, set())
    assert conflicting_roles(frozenset(pair)) == (set(pair) if in_conflict else set())


@pytest.mark.parametrize("role", sorted(ROLE_PERMISSIONS))
def test_no_role_is_in_conflict_on_its_own(role: str) -> None:
    """Otherwise every account holding it would be refused."""
    assert conflicting_roles(frozenset({role})) == frozenset()


@pytest.mark.parametrize("permission", list(Permission), ids=str)
def test_the_officer_view_conflicts_with_exactly_what_reveals_or_shapes_the_draw(
    permission: Permission,
) -> None:
    expected = {INSTRUCT, permission} if permission in REVEALING else set()

    assert conflicting_permissions(frozenset({INSTRUCT, permission})) == expected


@pytest.mark.parametrize(
    "granted",
    [P.AUDIT_READ, P.POLICIES_APPROVE, P.RULES_APPROVE, P.DECISIONS_INSPECT, P.DECISIONS_CREATE],
    ids=str,
)
def test_a_role_added_later_is_judged_by_what_it_grants(
    monkeypatch: pytest.MonkeyPatch, granted: Permission
) -> None:
    table = {**ROLE_PERMISSIONS, "newcomer": frozenset({P.DECISIONS_READ, granted})}
    monkeypatch.setattr(permissions, "ROLE_PERMISSIONS", MappingProxyType(table))

    roles = frozenset({"verifier", "newcomer"})

    assert conflicting_roles(roles) == roles
    assert conflicting_permissions(permissions_for(roles)) == {INSTRUCT, granted}


def test_only_the_roles_in_conflict_are_named_and_unknown_roles_grant_nothing() -> None:
    assert conflicting_roles(frozenset({"verifier", "auditor", "superuser"})) == {
        "verifier",
        "auditor",
    }
    assert conflicting_roles(frozenset({"verifier", "superuser"})) == frozenset()
    assert conflicting_roles(frozenset({"integrator", "auditor", "risk_admin"})) == frozenset()


# --- refused when a token is verified ------------------------------------------------


@pytest.fixture(scope="module")
def keys() -> PlatformKeys:
    return PlatformKeys.load(make_settings())


def _refusal(verifier: TokenVerifier, token: str) -> RoleConflict:
    with pytest.raises(RoleConflict) as refused:
        verifier.authenticate(token, _enabled)
    return refused.value


def test_dev_token_with_conflicting_roles_is_refused_naming_the_permissions(
    keys: PlatformKeys,
) -> None:
    token = _dev_token(roles=["verifier", "rule_author", "integrator"])

    refusal = _refusal(TokenVerifier(make_settings(), keys), token)

    assert (refusal.status_code, refusal.code) == (403, "role_conflict")
    assert "decisions:instruct" in refusal.message
    revealing = "decisions:create, decisions:inspect, policies:read, rules:read, rules:write"
    assert revealing in refusal.message
    assert token not in refusal.message
    assert refusal.details == {
        "roles": ["integrator", "rule_author", "verifier"],
        "permissions": [
            "decisions:create",
            "decisions:inspect",
            "decisions:instruct",
            "policies:read",
            "rules:read",
            "rules:write",
        ],
    }


def test_oidc_token_whose_claim_maps_to_conflicting_roles_is_refused(keys: PlatformKeys) -> None:
    idp_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    settings: Settings = _oidc_settings(oidc_roles_claim="realm_access.roles")
    verifier = TokenVerifier(settings, keys, _Jwks(idp_key))
    token = _oidc_token(idp_key, realm_access={"roles": ["auditor", "verifier"]})

    refusal = _refusal(verifier, token)

    assert refusal.details["roles"] == ["auditor", "verifier"]


def test_delegated_token_with_conflicting_roles_is_refused(keys: PlatformKeys) -> None:
    """A token an assistant was given before the roles were refused carries them still."""
    token = keys.issue_token("alice", PLUGIN, ["risk_admin", "verifier"], 300).token

    refusal = _refusal(TokenVerifier(make_settings(), keys), token)

    assert refusal.details["roles"] == ["risk_admin", "verifier"]


def test_conflicting_roles_are_not_disclosed_for_a_token_that_does_not_verify(
    keys: PlatformKeys,
) -> None:
    claims = {"iss": "portorium-dev", "sub": "alice", "roles": ["verifier", "auditor"]}
    forged = jwt.encode({**claims, "exp": 4_102_444_800}, "x" * len(DEV_SECRET), algorithm="HS256")

    with pytest.raises(Unauthenticated):
        TokenVerifier(make_settings(), keys).authenticate(forged, _enabled)


def test_refusal_names_its_subject_for_the_access_log_and_logs_nothing_itself(
    keys: PlatformKeys, caplog: pytest.LogCaptureFixture
) -> None:
    """The access log writes the one warning of a refused request (``test_access_log``)."""
    token = keys.issue_token("officer-flo", PLUGIN, ["verifier", "auditor"], 300).token

    with caplog.at_level(logging.INFO, logger="portorium.auth.tokens"):
        refusal = _refusal(TokenVerifier(make_settings(), keys), token)

    assert refusal.subject == "officer-flo"
    assert refusal.log_fields() == {
        "roles": ["auditor", "verifier"],
        "permissions": refusal.details["permissions"],
        "delegated_plugin": PLUGIN,
    }
    assert caplog.records == []
