from __future__ import annotations

import pytest

from portorium.auth.permissions import DELEGATED_PERMISSIONS, ROLE_PERMISSIONS, Permission
from portorium.auth.principal import Principal

P = Permission

EXPECTED = {
    "integrator": {P.DECISIONS_CREATE, P.DECISIONS_READ},
    "verifier": {
        P.DECISIONS_READ,
        P.DECISIONS_INSTRUCT,
        P.PLUGINS_READ,
        P.PLUGINS_USE,
        P.OUTCOMES_READ,
        P.OUTCOMES_RECORD,
        P.SETTINGS_READ,
    },
    "rule_author": {
        P.RULES_READ,
        P.RULES_WRITE,
        P.POLICIES_READ,
        P.DECISIONS_READ,
        P.DECISIONS_INSPECT,
        P.PLUGINS_READ,
        P.PLUGINS_USE,
        P.OUTCOMES_READ,
        P.SETTINGS_READ,
    },
    "rule_approver": {
        P.RULES_READ,
        P.RULES_APPROVE,
        P.RULES_PAUSE,
        P.POLICIES_READ,
        P.DECISIONS_READ,
        P.DECISIONS_INSPECT,
        P.PLUGINS_READ,
        P.PLUGINS_USE,
        P.OUTCOMES_READ,
        P.SETTINGS_READ,
    },
    "risk_admin": {
        P.RULES_READ,
        P.RULES_PAUSE,
        P.POLICIES_READ,
        P.POLICIES_WRITE,
        P.POLICIES_APPROVE,
        P.PLUGINS_READ,
        P.PLUGINS_MANAGE,
        P.PLUGINS_USE,
        P.DECISIONS_READ,
        P.DECISIONS_INSPECT,
        P.DECISIONS_VERIFY,
        P.AUDIT_READ,
        P.OUTCOMES_READ,
        P.TAXONOMY_WRITE,
        P.TAXONOMY_APPROVE,
        P.SETTINGS_READ,
        P.SETTINGS_MANAGE,
        P.SETTINGS_APPROVE,
    },
    "auditor": {
        P.RULES_READ,
        P.POLICIES_READ,
        P.DECISIONS_READ,
        P.DECISIONS_INSPECT,
        P.DECISIONS_VERIFY,
        P.PLUGINS_READ,
        P.AUDIT_READ,
        P.OUTCOMES_READ,
        P.SETTINGS_READ,
    },
}


def test_role_table_matches_the_specification() -> None:
    assert {role: set(granted) for role, granted in ROLE_PERMISSIONS.items()} == EXPECTED


@pytest.mark.parametrize("role", sorted(EXPECTED))
def test_each_role_has_exactly_its_permissions(role: str) -> None:
    principal = Principal(subject="someone", roles=frozenset({role}))

    assert {p for p in Permission if principal.has(p)} == EXPECTED[role]


def test_unknown_roles_grant_nothing() -> None:
    principal = Principal(subject="someone", roles=frozenset({"superuser", "admin"}))

    assert not any(principal.has(p) for p in Permission)


def test_roles_combine() -> None:
    principal = Principal(subject="someone", roles=frozenset({"integrator", "auditor"}))

    assert principal.has(P.DECISIONS_CREATE)
    assert principal.has(P.AUDIT_READ)


def test_integrator_and_verifier_are_the_only_decision_readers_that_cannot_inspect() -> None:
    readers = {role for role, granted in EXPECTED.items() if P.DECISIONS_READ in granted}
    inspectors = {role for role, granted in EXPECTED.items() if P.DECISIONS_INSPECT in granted}

    assert readers - inspectors == {"integrator", "verifier"}


def test_only_the_verifier_is_instructed_and_it_cannot_also_inspect() -> None:
    instructed = {role for role, granted in EXPECTED.items() if P.DECISIONS_INSTRUCT in granted}

    assert instructed == {"verifier"}
    assert P.DECISIONS_INSPECT not in EXPECTED["verifier"]
    assert P.DECISIONS_VERIFY not in EXPECTED["verifier"]


def test_delegated_principal_is_limited_to_reading_decisions_rules_policies_outcomes_settings() -> (
    None
):
    principal = Principal(
        subject="someone", roles=frozenset(EXPECTED), delegated_plugin="legal-assistant"
    )

    assert {p for p in Permission if principal.has(p)} == set(DELEGATED_PERMISSIONS)
    assert set(DELEGATED_PERMISSIONS) == {
        P.DECISIONS_READ,
        P.DECISIONS_INSPECT,
        P.DECISIONS_INSTRUCT,
        P.RULES_READ,
        P.POLICIES_READ,
        P.OUTCOMES_READ,
        P.SETTINGS_READ,
    }


def test_delegation_never_adds_a_permission_the_roles_lack() -> None:
    principal = Principal(
        subject="someone", roles=frozenset({"integrator"}), delegated_plugin="legal-assistant"
    )

    assert {p for p in Permission if principal.has(p)} == {P.DECISIONS_READ}


def test_token_delegated_by_a_verifier_keeps_the_officer_view_and_gains_no_full_view() -> None:
    principal = Principal(
        subject="someone", roles=frozenset({"verifier"}), delegated_plugin="legal-assistant"
    )

    assert {p for p in Permission if principal.has(p)} == {
        P.DECISIONS_READ,
        P.DECISIONS_INSTRUCT,
        P.OUTCOMES_READ,
        P.SETTINGS_READ,
    }


def test_only_the_risk_admin_governs_the_taxonomy_and_every_role_but_the_integrator_reads_it() -> (
    None
):
    writers = {role for role, granted in EXPECTED.items() if P.TAXONOMY_WRITE in granted}
    approvers = {role for role, granted in EXPECTED.items() if P.TAXONOMY_APPROVE in granted}
    readers = {role for role, granted in EXPECTED.items() if P.OUTCOMES_READ in granted}

    assert writers == approvers == {"risk_admin"}
    assert readers == set(EXPECTED) - {"integrator"}


def test_only_the_risk_admin_manages_settings_and_every_role_but_the_integrator_reads_them() -> (
    None
):
    managers = {role for role, granted in EXPECTED.items() if P.SETTINGS_MANAGE in granted}
    approvers = {role for role, granted in EXPECTED.items() if P.SETTINGS_APPROVE in granted}
    readers = {role for role, granted in EXPECTED.items() if P.SETTINGS_READ in granted}

    assert managers == approvers == {"risk_admin"}
    assert readers == set(EXPECTED) - {"integrator"}


def test_only_the_verifier_records_outcomes_and_a_delegated_token_never_does() -> None:
    recorders = {role for role, granted in EXPECTED.items() if P.OUTCOMES_RECORD in granted}
    delegated = Principal(
        subject="flo", roles=frozenset({"verifier"}), delegated_plugin="legal-assistant"
    )

    assert recorders == {"verifier"}
    assert P.OUTCOMES_RECORD not in DELEGATED_PERMISSIONS
    assert not delegated.has(P.OUTCOMES_RECORD)
    assert delegated.has(P.OUTCOMES_READ)
