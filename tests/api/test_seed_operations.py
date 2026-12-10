"""The development seed, run through the API on the test database: what a reviewer finds after
``make dev``, read back as the people who will use the next screens."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from seed_api import PEOPLE, Api, in_process
from seed_dev import seed, seed_operations
from seed_signals import HOST, PLUGIN_ID, answer

from portorium.auth.permissions import ROLE_PERMISSIONS, conflicting_roles
from portorium.settings import Settings
from tests.conftest import FakePluginHosts
from tests.support import make_settings

OFFICER, ANALYST, AUDITOR = "officer-m", "author-c", "auditor-e"
CONSOLE_PEOPLE = Path(__file__).resolve().parents[2] / "console" / "src" / "features" / "people.ts"
CONSOLE_PERSON = re.compile(r"\{ subject: '([^']+)', name: '[^']+', role: '([^']+)'")


@pytest.fixture
def settings() -> Settings:
    """The seed signs its people in through development sign-in."""
    return make_settings(dev_sign_in=True)


@pytest.fixture
def api(app: FastAPI, plugin_hosts: FakePluginHosts) -> Iterator[Api]:
    plugin_hosts.handlers[HOST] = answer
    with app.state.session_factory() as session, session.begin():
        seed(session)
    with in_process(app) as api:
        yield api


@pytest.fixture
def seeded(api: Api) -> Api:
    seed_operations(api)
    return api


def _listed(api: Api, status: str) -> dict[str, tuple[int, str, str, str | None]]:
    items = api.get(OFFICER, "/v1/inspections", status=status, limit=200)
    return {
        item["declaration_id"]: (
            item["declaration_version"],
            item["channel"],
            item["control_type"],
            (item["inspection"] or {}).get("owner"),
        )
        for item in items
    }


def _decisions(api: Api, declaration_id: str) -> list[dict[str, Any]]:
    decided: list[dict[str, Any]] = api.get(AUDITOR, "/v1/decisions", declaration_id=declaration_id)
    return decided


def test_every_development_person_holds_one_role_that_may_be_held_alone() -> None:
    for subject, roles in PEOPLE.items():
        assert len(roles) == 1, subject
        assert set(roles) <= set(ROLE_PERMISSIONS), subject
        assert not conflicting_roles(frozenset(roles)), subject


def test_the_console_offers_the_seeds_people_with_the_same_roles() -> None:
    """The seed's data names them; the console shows those subjects with their names."""
    offered = CONSOLE_PERSON.findall(CONSOLE_PEOPLE.read_text(encoding="utf-8"))

    assert {subject: (role,) for subject, role in offered} == {
        subject: roles for subject, roles in PEOPLE.items() if subject != "connector-1"
    }


def _officers_find_inspections_in_every_state_and_declarations_waiting(seeded: Api) -> None:
    waiting = _listed(seeded, "waiting")

    assert waiting["DEV-2026-000301"] == (2, "red", "physical", None)
    assert waiting["DEV-2026-000302"] == (1, "orange", "documentary", None)
    assert waiting["DEV-2026-000303"] == (1, "orange", "scanner", None)
    assert _listed(seeded, "open") == {"DEV-2026-000201": (1, "red", "physical", "officer-m")}
    assert _listed(seeded, "paused") == {"DEV-2026-000202": (1, "red", "physical", "officer-n")}
    assert _listed(seeded, "pending_external") == {
        "DEV-2026-000203": (1, "orange", "documentary", "officer-m")
    }


def _the_open_inspection_holds_a_correction_findings_a_proposal_and_reason_checks(
    seeded: Api,
) -> None:
    (item,) = seeded.get(OFFICER, "/v1/inspections", status="open")
    inspection = seeded.get(OFFICER, f"/v1/inspections/{item['inspection']['id']}")
    draft = inspection["draft"]

    assert [(c["path"], c["resolution"]["kind"]) for c in draft["corrections"]] == [
        ("line.quantity", "confirmed")
    ]
    assert [(f["type"], f["provenance"]["source"]) for f in draft["findings"]] == [
        ("QTY.001", "correction"),
        ("ORG.005", "officer"),
    ]
    assert [(p["type"], p["status"], p["plugin_id"]) for p in draft["proposals"]] == [
        ("VAL.001", "proposed", PLUGIN_ID)
    ]
    assert sorted(str(check["answer"]) for check in draft["reason_checks"]) == [
        "None",
        "confirmed",
    ]
    assert draft["details"]["documents_checked"] == [0, 1]


def _a_standing_holds_the_amended_declaration_and_officers_are_told_so(seeded: Api) -> None:
    latest, first = _decisions(seeded, "DEV-2026-000301")

    result = seeded.get(AUDITOR, f"/v1/decisions/{latest['id']}")["result"]
    told = seeded.get(OFFICER, f"/v1/decisions/{latest['id']}")["reasons"]

    assert result["unheld"] == {"channel": "green", "control_type": "none"}
    assert result["standing"]["since_version"] == first["declaration_version"] == 1
    assert told == [{"kind": "standing", "since_version": 1}]


def _declarations_carry_documents_signals_and_proposals(seeded: Api) -> None:
    (decision,) = _decisions(seeded, "DEV-2026-000201")

    full = seeded.get(AUDITOR, f"/v1/decisions/{decision['id']}")

    assert [document["kind"] for document in full["declaration"]["documents"]] == [
        "invoice",
        "packing_list",
        "transport_document",
    ]
    (call,) = full["plugin_calls"]
    assert (call["plugin_id"], call["status"], len(call["proposed_findings"])) == (
        PLUGIN_ID,
        "ok",
        1,
    )


def _a_green_declaration_stays_green_unless_drawn(seeded: Api) -> None:
    for number in range(401, 405):
        (decision,) = _decisions(seeded, f"DEV-2026-{number:06d}")
        full = seeded.get(AUDITOR, f"/v1/decisions/{decision['id']}")["result"]
        assert full["baseline"] == {"channel": "green", "control_type": "none"}


def _signed_reports_verify_and_so_does_the_audit_log(seeded: Api) -> None:
    (report,) = seeded.get(OFFICER, "/v1/reports", declaration_id="DEV-2026-000102")

    verified = seeded.post(AUDITOR, f"/v1/reports/{report['id']}/verify")

    assert verified["status"] == "reproduced"
    assert seeded.get(AUDITOR, "/v1/audit/verify")["valid"] is True


def _analysts_see_the_footwear_rules_precision(seeded: Api) -> None:
    rules = {rule["title"]: rule for rule in seeded.get(ANALYST, "/v1/rules")}
    footwear = rules["Footwear, chapter 64"]
    path = f"/v1/rules/{footwear['rule_id']}/versions/{footwear['version']}/performance"

    measured = seeded.get(ANALYST, path)["rule"]

    (documentary,) = measured["by_control_type"]
    precision = documentary["all"]["precision"]
    assert (precision["status"], precision["value"]) == ("shown", 0.4)
    assert measured["selectivity"]["status"] == "shown"
    assert rules["Garments from several origins"]["status"] == "in_review"


def _the_stand_in_is_disabled_once_the_seed_is_done(seeded: Api) -> None:
    plugin = seeded.get(AUDITOR, f"/v1/plugins/{PLUGIN_ID}")

    assert plugin["enabled"] is False


def test_a_reviewer_finds_every_state_the_next_screens_show(seeded: Api) -> None:
    """One seed, read back by everyone: seeding takes seconds, so it runs once here."""
    _officers_find_inspections_in_every_state_and_declarations_waiting(seeded)
    _the_open_inspection_holds_a_correction_findings_a_proposal_and_reason_checks(seeded)
    _a_standing_holds_the_amended_declaration_and_officers_are_told_so(seeded)
    _declarations_carry_documents_signals_and_proposals(seeded)
    _a_green_declaration_stays_green_unless_drawn(seeded)
    _signed_reports_verify_and_so_does_the_audit_log(seeded)
    _analysts_see_the_footwear_rules_precision(seeded)
    _the_stand_in_is_disabled_once_the_seed_is_done(seeded)


def test_seeding_again_changes_nothing(seeded: Api) -> None:
    before = seeded.get(AUDITOR, "/v1/audit/verify")["entries"]

    message = seed_operations(seeded)

    assert "already" in message
    assert seeded.get(AUDITOR, "/v1/audit/verify")["entries"] == before
