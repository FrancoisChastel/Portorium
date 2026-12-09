"""``POST .../suggest`` is the first route that can spend a model's budget: an officer may ask at
most ``PORTORIUM_SUGGEST_PER_MINUTE`` times a minute (per process), then gets ``429``."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from portorium.settings import Settings
from tests.conftest import FakePluginHosts
from tests.inspections_support import OTHER_OFFICER, decide, in_force, opened
from tests.suggest_support import ask, events, suggester
from tests.support import data, error, make_settings


@pytest.fixture
def settings() -> Settings:
    return make_settings(suggest_per_minute=2)


def test_an_officer_who_asks_too_often_is_told_to_wait_and_nothing_is_called(
    client: TestClient, plugin_hosts: FakePluginHosts
) -> None:
    in_force(client)
    mine = opened(client, decide(client)["id"])
    theirs = opened(client, decide(client, declaration_id="D-2")["id"], OTHER_OFFICER)
    fake = suggester(client, plugin_hosts)
    seen: dict[str, Any] = mine
    for _ in range(2):
        seen = seen | {"sequence": data(ask(client, seen))["sequence"]}

    refused = ask(client, seen)
    other = ask(client, theirs, headers=OTHER_OFFICER)

    assert (refused.status_code, error(refused)["code"]) == (429, "too_many_suggestions")
    assert 0 < int(refused.headers["Retry-After"]) <= 60
    assert len(fake.seen) == 3
    assert [e["kind"] for e in events(client, seen)].count("suggestion_recorded") == 2
    assert other.status_code == 200


def test_the_default_is_twenty_a_minute() -> None:
    assert make_settings().suggest_per_minute == 20
