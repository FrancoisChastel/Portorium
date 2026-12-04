# 0001. Python core with a pure decision kernel

- Status: accepted
- Date: 2026-12-04

## Context

The prototype this project grew out of was a browser application with no backend. Its reusable logic
(rule evaluation, the decision cascade) was TypeScript. The services expected to become plugins, and
the machine-learning work the roadmap calls for, are Python.

A decision must be reproducible years later for an audit. That is hard to guarantee if the logic
reads a clock, a database or a network while it runs.

## Decision

The core is a Python 3.12 service (FastAPI, SQLAlchemy, PostgreSQL). The decision logic is a kernel of
pure functions with no I/O; a service layer gathers the inputs and stores the result.

Database access is synchronous. Calls to signal providers run in parallel on a thread pool.

## Consequences

- One language across the core, the plugins and data-science work.
- The prototype's rule evaluator and cascade were rewritten rather than reused, with their semantics
  pinned by tests.
- Replay calls the same function as the original decision, with stored arguments.
- Synchronous database access is simpler to reason about and test. If decision throughput requires
  it, the service layer can move to async without touching the kernel.

## Alternatives considered

- **TypeScript core.** Would have reused the prototype's logic directly, but split the ecosystem
  across two languages and put the core in a different language from the modelling work.
- **Async SQLAlchemy from the start.** More moving parts and harder tests for no measured need.
