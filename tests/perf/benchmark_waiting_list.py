"""Time the waiting list and start next's search in PostgreSQL, with and without ADR 0015.

    PORTORIUM_TEST_DATABASE_URL=postgresql://... \
        uv run python -m tests.perf.benchmark_waiting_list 100000

It **empties** that database, writes a policy through the API, then decisions in bulk SQL with
real snapshots (five lines, about 1.9 KB) and real results (rule hits with triggers, signals, the
draw, about 1.2 KB; a held one also carries ``unheld`` and ``standing``), so rows are as large as
in production. A quarter of the declarations are controlled, 2% are amended once (one in two of
the controlled ones' amendments held only at the earlier control), and 90% of controlled first
versions have a signed report (``setseed`` fixed). It times each query five times with the
predicate the list ships with, which also tests a version's own outcome through
``decisions.unheld_control_type`` (ADR 0015), and without that test, then empties the database
again. It is not a test: pytest does not collect it.
"""

from __future__ import annotations

import json
import os
import statistics
import sys
import time
from collections.abc import Callable
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import Engine, text, true
from sqlalchemy.orm import Session

from portorium.db import create_db_engine
from portorium.decisions.engine import decide, hold
from portorium.decisions.standing import Standing
from portorium.inspections import lists
from portorium.main import create_app
from portorium.migrate import upgrade_to_head
from tests.conftest import _truncate_everything
from tests.factories import SEED, SEED_ID, comparison, declaration, line, policy, rule
from tests.support import active_policy, make_settings, set_triggers

PLAN = """
CREATE TEMP TABLE plan AS
SELECT i, v,
  md5('d' || i || '-' || v)::uuid::text AS decision_id,
  'D-' || lpad(i::text, 7, '0') AS declaration_id,
  'OFF-' || (i % 5) AS office,
  timestamptz '2026-01-01' + i * interval '20 seconds' + (v - 1) * interval '1 day' AS decided_at,
  random() AS draw,
  CASE WHEN random() < 0.25 THEN 'orange' ELSE 'green' END AS first_channel
FROM generate_series(1, :n) i
CROSS JOIN LATERAL generate_series(1, CASE WHEN i % 50 = 0 THEN 2 ELSE 1 END) v
"""
OUTCOME = """
CREATE TEMP TABLE outcome AS
SELECT p.*,
  CASE WHEN p.v = 1 THEN p.first_channel
       WHEN p.first_channel = 'orange' THEN 'orange'
       ELSE 'green' END AS channel,
  CASE WHEN p.v = 1 OR p.first_channel = 'green' THEN 'plain'
       WHEN p.i % 100 = 0 THEN 'held'
       ELSE 'own' END AS kind
FROM plan p
"""
WRITES = """
INSERT INTO decisions (id, declaration_id, declaration_version, declaration, policy_version,
  channel, control_type, baseline_channel, baseline_control_type, unheld_control_type, result,
  evaluated_rules,
  plugin_calls, seed_id, engine_version, decided_at, requested_by)
SELECT decision_id, declaration_id, v,
  jsonb_set(jsonb_set(CAST(:snapshot AS jsonb), '{office}', to_jsonb(office)),
            '{declaration_id}', to_jsonb(declaration_id)),
  :policy, channel, pg_temp.ctl(channel),
  CASE WHEN kind = 'held' THEN 'green' ELSE channel END,
  CASE WHEN kind = 'held' THEN 'none' ELSE pg_temp.ctl(channel) END,
  CASE WHEN kind = 'held' THEN 'none' END,
  jsonb_set(CASE WHEN kind = 'held' THEN CAST(:held AS jsonb)
                 WHEN channel = 'orange' THEN CAST(:flagged AS jsonb)
                 ELSE CAST(:clean AS jsonb) END,
            '{random,draw}', to_jsonb(draw)),
  '[]'::jsonb, '[]'::jsonb, 'seed-1', '0.2.0.dev0', decided_at, 'bench'
FROM outcome;
CREATE TEMP TABLE inspected AS SELECT * FROM outcome
WHERE channel = 'orange' AND v = 1 AND random() < 0.9;
INSERT INTO inspections SELECT md5('i' || decision_id)::uuid::text, decision_id, decision_id,
  declaration_id, v, office, 'signed', 'officer-' || (i % 40), decided_at + interval '2 hours',
  decided_at + interval '3 hours', decided_at + interval '3 hours', 1, 1, :policy, 5,
  repeat('a', 64)
FROM inspected;
INSERT INTO inspection_reports SELECT md5('r' || decision_id)::uuid::text,
  md5('i' || decision_id)::uuid::text, 1, NULL, declaration_id, v, decision_id, decision_id, office,
  'compliant', NULL, 'officer-' || (i % 40), decided_at + interval '3 hours', 5, repeat('a', 64),
  '{}'::jsonb, repeat('b', 64), 1, repeat('c', 64), 'bench-key', 'bench-signature'
FROM inspected
"""
CONTROL_TYPE = """
CREATE OR REPLACE FUNCTION pg_temp.ctl(channel text) RETURNS text LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE channel WHEN 'orange' THEN 'documentary' ELSE 'none' END
$$
"""


def _templates() -> dict[str, str]:
    lines = [line(n, description="Leather footwear, rubber soles, assorted sizes") for n in (1, 2)]
    lines += [line(n, hs_code="61091000", description="Cotton T-shirts") for n in (3, 4, 5)]
    subject = declaration(line_items=lines)
    document = policy()
    signals = {"ml-scorer.p_fraud": 0.12, "value-outlier.low_value_per_kg": 0.1}
    hits = [rule(f"R-{n:010d}", comparison("hs.chapter", "equals", "64")) for n in range(3)]
    flagged = decide(subject, hits, signals, document, SEED, SEED_ID)
    clean = decide(subject, [], signals, document, SEED, SEED_ID)
    assert (clean.outcome.channel, flagged.outcome.channel) == ("green", "orange")
    standing = Standing(since_version=1, channel="orange", control_type="documentary")
    held = hold(clean, standing, document)
    return {
        "snapshot": json.dumps(subject.model_dump(mode="json")),
        "flagged": flagged.model_dump_json(),
        "clean": clean.model_dump_json(),
        "held": held.model_dump_json(),
    }


def _generate(engine: Engine, declarations: int, policy_version: int) -> None:
    values: dict[str, Any] = {**_templates(), "policy": policy_version, "n": declarations}
    with engine.begin() as connection:
        set_triggers(connection, enabled=False)
        connection.execute(text("SELECT setseed(0.42)"))
        connection.execute(text(CONTROL_TYPE))
        for statement in (PLAN, OUTCOME, *WRITES.split(";\n")):
            connection.execute(text(statement), values)
        set_triggers(connection, enabled=True)
    with engine.connect() as connection:
        connection.execution_options(isolation_level="AUTOCOMMIT").execute(text("ANALYZE"))


def _timed(engine: Engine, run: Callable[[Session], object]) -> list[float]:
    times = []
    for _ in range(5):
        with Session(engine) as session:
            started = time.perf_counter()
            run(session)
            times.append(time.perf_counter() - started)
            session.rollback()
    return times


QUERIES: dict[str, Callable[[Session], object]] = {
    "list, network (page + count)": lambda s: lists.waiting(s, None, 50, 0),
    "list, one office (page + count)": lambda s: lists.waiting(s, "OFF-0", 50, 0),
    "start next, network": lambda s: lists.oldest_waiting(s, None, set()),
    "start next, one office": lambda s: lists.oldest_waiting(s, "OFF-0", set()),
}


def _measure(engine: Engine, label: str) -> None:
    with Session(engine) as session:
        waiting = lists.waiting(session, None, 1, 0)[1]
    sys.stdout.write(f" {label} ({waiting} declarations waiting)\n")
    for name, run in QUERIES.items():
        times = _timed(engine, run)
        runs = ", ".join(f"{seconds * 1000:.0f}" for seconds in times)
        sys.stdout.write(
            f"  {name:32} median {statistics.median(times) * 1000:6.0f} ms  ({runs})\n"
        )


def benchmark(url: str, declarations: int) -> None:
    upgrade_to_head(url)
    engine = create_db_engine(url)
    _truncate_everything(engine)
    with TestClient(create_app(make_settings(database_url=url))) as client:
        version = active_policy(client)["version"]
    started = time.perf_counter()
    _generate(engine, declarations, version)
    with engine.connect() as connection:
        toasted = connection.execute(
            text(
                "SELECT pg_size_pretty(pg_relation_size(reltoastrelid)), "
                "pg_size_pretty(pg_relation_size('decisions')) FROM pg_class "
                "WHERE relname = 'decisions'"
            )
        ).one()
        held = connection.execute(
            text("SELECT count(*) FROM decisions WHERE result ? 'unheld'")
        ).scalar_one()
    sys.stdout.write(
        f"\n{declarations} declarations, generated in {time.perf_counter() - started:.0f} s; "
        f"decisions {toasted[1]} (TOAST {toasted[0]}), {held} held\n"
    )
    shipped = lists._own_control
    _measure(engine, "as shipped: the own outcome tested on the column")
    lists._own_control = lambda entity, controls: true()
    _measure(engine, "before ADR 0015: no test of the own outcome")
    lists._own_control = shipped
    _truncate_everything(engine)
    engine.dispose()


def main() -> None:
    url = os.environ["PORTORIUM_TEST_DATABASE_URL"]
    for declarations in [int(argument) for argument in sys.argv[1:]] or [100_000]:
        benchmark(url, declarations)


if __name__ == "__main__":
    main()
