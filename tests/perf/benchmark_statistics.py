"""Time the statistics queries on synthetic decisions in PostgreSQL.

    PORTORIUM_TEST_DATABASE_URL=postgresql://... \
        uv run python -m tests.perf.benchmark_statistics 100000 500000

It **empties** that database, then writes the policy, 100 rules, the taxonomy and the settings
through the API, and the decisions, their index rows, inspections and signed reports in bulk SQL
(triggers off, ``setseed`` fixed), so the volumes are reachable in minutes. Each declaration is
at one of five offices, imports and exports; 2% are amended once. 15% of decisions are hit by one
of the rules, a signal is scored on every one, five office rates draw 2% to 10% into the control
group, and 90% of the declarations sent to control have a signed report whose frozen inputs are
padded to a realistic size. It then times every statistics query, three runs each, and empties the
database again. It is not a test: pytest does not collect it.
"""

from __future__ import annotations

import json
import os
import statistics
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from portorium.db import create_db_engine
from portorium.inspections.lists import policies
from portorium.main import create_app
from portorium.migrate import upgrade_to_head
from portorium.statistics import flags, inspected, queries, service
from tests.conftest import _truncate_everything
from tests.inspections_support import active_settings, active_taxonomy
from tests.support import active_policy, active_rule, make_settings, set_triggers

RULES = 100
MONTH = (datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 2, 1, tzinfo=UTC))
"""The month the random-check monitor is timed on: the first, which 100,000 decisions at one every
20 seconds (about 23 days) already fill."""
POLICY = {
    "signal_thresholds": [
        {
            "signal": "ml-scorer.p_fraud",
            "at_least": 0.97,
            "channel": "red",
            "control_type": "physical",
        },
        {
            "signal": "ml-scorer.p_fraud",
            "at_least": 0.9,
            "channel": "orange",
            "control_type": "documentary",
        },
    ],
    "random": {
        "default_rate": 0.02,
        "segment_by": ["office", "flow"],
        "rates": {"OFF-0:import": 0.1, "OFF-0:export": 0.1, "OFF-1:import": 0.05},
        "channel": "orange",
        "control_type": "documentary",
    },
}
PLAN = """
CREATE TEMP TABLE plan AS
SELECT i, v,
  md5('d' || i || '-' || v)::uuid::text AS decision_id,
  'D-' || lpad(i::text, 7, '0') AS declaration_id,
  'OFF-' || (i % 5) AS office,
  CASE WHEN (i + v) % 2 = 0 THEN 'import' ELSE 'export' END AS flow,
  timestamptz '2026-01-01' + i * interval '20 seconds' + (v - 1) * interval '1 day' AS decided_at,
  ('x' || substr(md5('draw' || i), 1, 8))::bit(32)::bigint / 4294967296.0 AS draw,
  random() AS score, random() AS finding
FROM generate_series(1, :n) i
CROSS JOIN LATERAL generate_series(1, CASE WHEN i % 50 = 0 THEN 2 ELSE 1 END) v
"""
"""One draw per declaration, from a hash of its number, as the HMAC gives every version the same."""
FACTS = """
CREATE TEMP TABLE planned AS
SELECT p.*, p.office || ':' || p.flow AS segment,
  CASE WHEN p.office = 'OFF-0' THEN 0.1 WHEN p.office || p.flow = 'OFF-1import' THEN 0.05
       ELSE 0.02 END AS rate
FROM plan p;
CREATE TEMP TABLE hits AS
SELECT p.decision_id, (SELECT array_agg(rule_id) FROM rules)[1 + floor(random() * :rules)::int]
  AS rule_id
FROM planned p WHERE random() < 0.15;
CREATE TEMP TABLE outcome AS
SELECT p.*, p.draw < p.rate AS selected,
  EXISTS (SELECT 1 FROM hits h WHERE h.decision_id = p.decision_id) AS hit,
  CASE WHEN p.score >= 0.97 THEN 'red'
       WHEN p.score >= 0.9 OR p.draw < p.rate
         OR EXISTS (SELECT 1 FROM hits h WHERE h.decision_id = p.decision_id) THEN 'orange'
       ELSE 'green' END AS channel
FROM planned p;
"""
WRITES = """
INSERT INTO rule_sets (id, rules) VALUES (:rule_set, CAST(:members AS jsonb));
INSERT INTO decisions SELECT decision_id, declaration_id, v,
  jsonb_build_object('office', office, 'flow', flow), 1,
  channel, ctl(channel), channel, ctl(channel), '{}'::jsonb, '[]'::jsonb, '[]'::jsonb,
  'seed-1', '0.1.0', decided_at, 'bench' FROM outcome;
INSERT INTO decision_facts SELECT decision_id, declaration_id, v, decided_at, 1, :rule_set,
  segment, rate, selected, channel, ctl(channel), channel, ctl(channel),
  CASE WHEN channel = 'green' THEN 'default' ELSE 'rules' END, 1 FROM outcome;
INSERT INTO decision_rule_hits
  SELECT decision_id, rule_id, 1, 'orange', 'documentary', false FROM hits;
INSERT INTO decision_signal_scores SELECT decision_id, 0, 'ml-scorer', 'ml-scorer.p_fraud', score,
  'ok', score >= 0.9 FROM outcome;
CREATE TEMP TABLE inspected AS SELECT * FROM outcome o
WHERE channel <> 'green' AND v = 1 AND random() < 0.9;
INSERT INTO inspections SELECT md5('i' || decision_id)::uuid::text, decision_id, decision_id,
  declaration_id, v, office, 'signed', 'officer-' || (i % 40), decided_at + interval '2 hours',
  decided_at + interval '3 hours', decided_at + interval '3 hours', 1, 1, 1, 5, repeat('a', 64)
FROM inspected;
INSERT INTO inspection_reports SELECT md5('r' || decision_id)::uuid::text,
  md5('i' || decision_id)::uuid::text, 1, NULL, declaration_id, v, decision_id, decision_id, office,
  CASE WHEN finding < 0.03 THEN 'not_performed' WHEN finding < 0.2 THEN 'irregularity'
       ELSE 'compliant' END,
  NULL, 'officer-' || (i % 40), decided_at + interval '3 hours', 5, repeat('a', 64),
  jsonb_build_object(
    'draft', jsonb_build_object(
      'details', jsonb_build_object('control_performed', ctl(channel)),
      'findings', CASE WHEN finding >= 0.03 AND finding < 0.2 THEN
        jsonb_build_array(jsonb_build_object('type', 'VAL.001', 'severity',
          CASE WHEN finding < 0.1 THEN 'high' ELSE 'low' END, 'left_for_risk_office', '[]'::jsonb))
        ELSE '[]'::jsonb END,
      'checklist', jsonb_build_array(
        jsonb_build_object('item', 'invoice', 'ticked', finding < 0.9))),
    'versions', jsonb_build_object('taxonomy', 1),
    'opening', jsonb_build_object('via', CASE WHEN i % 7 = 0 THEN 'direct' ELSE 'next' END),
    'times', jsonb_build_object('active_seconds', 300 + (i % 900)),
    'padding', (SELECT string_agg(md5(decision_id || g), '') FROM generate_series(1, 90) g)),
  repeat('b', 64), 1, repeat('c', 64), 'bench-key', 'bench-signature'
FROM inspected;
"""
CONTROL_TYPE = """
CREATE OR REPLACE FUNCTION pg_temp.ctl(channel text) RETURNS text LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE channel WHEN 'red' THEN 'physical' WHEN 'orange' THEN 'documentary' ELSE 'none' END
$$;
"""


def _in_force(engine: Engine, url: str) -> list[str]:
    """The policy, rules, taxonomy and settings, through the API; the rules' ids."""
    app = create_app(make_settings(database_url=url))
    with TestClient(app) as client:
        active_policy(client, **POLICY)
        rule_ids = [
            active_rule(client, title=f"Rule {number}")["rule_id"] for number in range(RULES)
        ]
        active_taxonomy(client)
        active_settings(client)
    return rule_ids


def _generate(engine: Engine, declarations: int, rule_ids: list[str]) -> None:
    members = [{"rule_id": rule_id, "version": 1} for rule_id in sorted(rule_ids)]
    with engine.begin() as connection:
        set_triggers(connection, enabled=False)
        connection.execute(text("SELECT setseed(0.42)"))
        connection.execute(text(CONTROL_TYPE))
        connection.execute(
            text("CREATE TEMP TABLE rules AS SELECT unnest(CAST(:ids AS text[])) AS rule_id"),
            {"ids": rule_ids},
        )
        connection.execute(text(PLAN), {"n": declarations})
        for statement in (FACTS + WRITES).replace("ctl(", "pg_temp.ctl(").split(";\n"):
            if statement.strip():
                connection.execute(
                    text(statement),
                    {"rule_set": "b" * 64, "members": _json(members), "rules": RULES},
                )
        set_triggers(connection, enabled=True)
    with engine.connect() as connection:
        connection.execution_options(isolation_level="AUTOCOMMIT").execute(text("ANALYZE"))


def _json(value: Any) -> str:
    return json.dumps(value)


def _timed(engine: Engine, run: Callable[[Session], object]) -> list[float]:
    times = []
    for _ in range(3):
        with Session(engine) as session:
            started = time.perf_counter()
            run(session)
            times.append(time.perf_counter() - started)
    return times


def _rules(as_of: datetime, limit: int) -> Callable[[Session], object]:
    config = service.config_of(make_settings())
    return lambda s: service.rule_performance(s, as_of, config, limit=limit, offset=0)


def _queries(as_of: datetime) -> dict[str, Callable[[Session], object]]:
    config = service.config_of(make_settings())
    return {
        "rules, page of 10": _rules(as_of, 10),
        "rules, page of 50": _rules(as_of, 50),
        "rules, page of 100": _rules(as_of, 100),
        "one rule version": lambda s: service.rule_performance(
            s, as_of, config, rule_id=_first_rule(s), limit=1, offset=0
        ),
        "thresholds": lambda s: service.threshold_performance(s, as_of, config, limit=50, offset=0),
        "control group": lambda s: service.control_group_figures(s, as_of, config, None),
        "random quality (one month)": lambda s: service.random_quality(s, *MONTH, config),
        "amendments": lambda s: service.amendments(s, as_of, 50, 0),
        "  read: control group members": lambda s: queries.members(s, as_of, policies(s)),
        "  read: latest reports": lambda s: queries.latest_reports(s, as_of),
        "  read: rule keys": lambda s: flags.rule_keys(s, as_of),
        "  read: hits of 100 rules": lambda s: flags.rule_hits(
            s, as_of, flags.rule_keys(s, as_of), policies(s)
        ),
        "  read: first reports (one month)": lambda s: inspected.first_reports(s, *MONTH),
    }


def _first_rule(session: Session) -> str:
    return str(session.execute(text("SELECT min(rule_id) FROM rule_versions")).scalar_one())


def _counts(engine: Engine) -> str:
    with engine.connect() as connection:
        found = {
            table: connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()  # noqa: S608
            for table in ("decisions", "decision_rule_hits", "inspection_reports")
        }
        members = connection.execute(
            text("SELECT count(DISTINCT declaration_id) FROM decision_facts WHERE selected")
        ).scalar_one()
    return ", ".join(f"{name} {count}" for name, count in {**found, "members": members}.items())


def benchmark(url: str, declarations: int) -> None:
    upgrade_to_head(url)
    engine = create_db_engine(url)
    _truncate_everything(engine)
    rule_ids = _in_force(engine, url)
    started = time.perf_counter()
    _generate(engine, declarations, rule_ids)
    generated = time.perf_counter() - started
    sys.stdout.write(
        f"\n{declarations} declarations ({_counts(engine)}), generated in {generated:.0f} s\n"
    )
    as_of = datetime(2027, 1, 1, tzinfo=UTC) + timedelta(days=1)
    for name, run in _queries(as_of).items():
        times = _timed(engine, run)
        runs = ", ".join(f"{seconds:.2f}" for seconds in times)
        sys.stdout.write(f"  {name:30} median {statistics.median(times):6.2f} s  (runs {runs})\n")
    _truncate_everything(engine)
    engine.dispose()


def main() -> None:
    url = os.environ["PORTORIUM_TEST_DATABASE_URL"]
    for declarations in [int(argument) for argument in sys.argv[1:]] or [100_000]:
        benchmark(url, declarations)


if __name__ == "__main__":
    main()
