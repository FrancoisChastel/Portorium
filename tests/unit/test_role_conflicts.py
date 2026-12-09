"""Roles that may not be held together: the officer's, with any that tells random checks apart.

The officer view hides the random draw (ADR 0013). A rule version gives a reason's
recommendation, the policy gives the random outcome, and the audit log and verification give the
baseline, so whoever reads them as well as the officer view can tell the random checks. The rule
is on permissions, so a role added later is judged by what it grants, not by its name.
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
    REVEALS_THE_DRAW,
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
REVEALING = {P.RULES_READ, P.POLICIES_READ, P.AUDIT_READ, P.DECISIONS_VERIFY}
"""Restated from the specification, so that changing the rule is a deliberate change here too."""
READS_RULES_AND_POLICIES = {INSTRUCT, P.RULES_READ, P.POLICIES_READ}
READS_EVERYTHING = READS_RULES_AND_POLICIES | {P.AUDIT_READ, P.DECISIONS_VERIFY}
MATRIX = {
    ("auditor", "verifier"): READS_EVERYTHING,
    ("risk_admin", "verifier"): READS_EVERYTHING,
    ("rule_approver", "verifier"): READS_RULES_AND_POLICIES,
    ("rule_author", "verifier"): READS_RULES_AND_POLICIES,
}
"""Every pair of roles in conflict, with the permissions in conflict. Any other pair may be held
together, the integrator with the verifier included."""
PAIRS = list(combinations(sorted(ROLE_PERMISSIONS), 2))


def test_the_permissions_that_reveal_the_draw_are_the_specified_ones() -> None:
    assert REVEALS_THE_DRAW == REVEALING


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
def test_the_officer_view_conflicts_with_exactly_the_reads_that_reveal_the_draw(
    permission: Permission,
) -> None:
    expected = {INSTRUCT, permission} if permission in REVEALING else set()

    assert conflicting_permissions(frozenset({INSTRUCT, permission})) == expected


def test_a_role_added_later_is_judged_by_what_it_grants(monkeypatch: pytest.MonkeyPatch) -> None:
    table = {**ROLE_PERMISSIONS, "supervisor": frozenset({P.DECISIONS_READ, P.AUDIT_READ})}
    monkeypatch.setattr(permissions, "ROLE_PERMISSIONS", MappingProxyType(table))

    roles = frozenset({"verifier", "supervisor", "integrator"})

    assert conflicting_roles(roles) == {"verifier", "supervisor"}
    assert conflicting_permissions(permissions_for(roles)) == {INSTRUCT, P.AUDIT_READ}


def test_only_the_roles_in_conflict_are_named_and_unknown_roles_grant_nothing() -> None:
    assert conflicting_roles(frozenset({"verifier", "auditor", "integrator", "superuser"})) == {
        "verifier",
        "auditor",
    }
    assert conflicting_roles(frozenset({"verifier", "superuser"})) == frozenset()


def test_every_role_that_changes_rules_or_policies_also_reads_them() -> None:
    """Approving, pausing or retiring a rule version returns it, and approving a policy returns
    the policy. Each role allowed to do so also reads them, so the rule covers it; a role that
    could change them without reading them would have to be added to the rule."""
    changes = {
        P.RULES_READ: {P.RULES_WRITE, P.RULES_APPROVE, P.RULES_PAUSE},
        P.POLICIES_READ: {P.POLICIES_WRITE, P.POLICIES_APPROVE},
    }

    for granted in ROLE_PERMISSIONS.values():
        for read, writes in changes.items():
            assert not granted & writes or read in granted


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
    assert "policies:read, rules:read" in refusal.message
    assert token not in refusal.message
    assert refusal.details == {
        "roles": ["rule_author", "verifier"],
        "permissions": ["decisions:instruct", "policies:read", "rules:read"],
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


def test_refusal_is_logged_with_the_subject_and_the_roles_and_never_the_token(
    keys: PlatformKeys, caplog: pytest.LogCaptureFixture
) -> None:
    token = _dev_token(sub="officer-flo", roles=["verifier", "auditor"])

    with caplog.at_level(logging.WARNING, logger="portorium.auth.tokens"):
        _refusal(TokenVerifier(make_settings(), keys), token)

    (record,) = [record for record in caplog.records if record.getMessage() == "role_conflict"]
    assert record.levelno == logging.WARNING
    logged = record.__dict__
    assert (logged["subject"], logged["roles"]) == ("officer-flo", ["auditor", "verifier"])
    assert token not in repr(logged)
