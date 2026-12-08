# 0009. One streaming protocol for assistant plugins

- Status: accepted
- Date: 2026-12-08

## Context

Contract version 1 fixes how an assistant learns who the user is and how it reads context from the
core. It does not fix the conversation itself. The two assistants that exist today, a legal one and
a data one, both stream progress, text, citations and artefacts, in similar but different formats.
A console that embeds both would need one adapter per assistant, and every new assistant would add
another.

## Decision

- The core **documents one event protocol** for assistants and ships its types and a conformance
  check (`portorium plugins check-assistant`). The core never proxies a conversation: as in
  version 1, the user's client calls the assistant directly with a delegated token.
- The protocol uses **server-sent events**. A request carries the message, an optional conversation
  identifier, a context (a decision, an outcome or a rule) and a locale. Events cover phases, tool
  calls, text deltas, citations with source identifiers, artefacts by reference, clarification
  requests, and exactly one terminal event: completed, failed or cancelled.
- The event names start from the set the data assistant already emits, to keep adapters small.
- The change is **additive**: an assistant declares support with `assistant_protocol: "1"` in its
  manifest. The plugin contract stays at version 1.

**Text to finding is a separate capability.** Turning an officer's sentence into candidate
findings needs no stream and no conversation. It is a synchronous `POST /v1/findings/suggest`,
declared in the manifest as `capabilities: ["text_to_findings"]`. Its candidates are validated
against the taxonomy by the core before they are shown.

## Consequences

- The console embeds any conforming assistant with one component.
- A plugin author can test conformance without running a console.
- Artefacts travel by reference, so large tables and charts stay out of the stream.
- The core still holds no language model and no conversation history.

## Alternatives considered

- **Proxying conversations through the core.** It would give one place for logging and rate
  limits, but it puts long-lived streams and assistant load on the decision service.
- **Contract version 2.** Unnecessary: nothing existing changes, and existing assistants remain
  valid without the new manifest field.
- **Leaving the format to each assistant.** The status quo, which is what makes integration costly.
