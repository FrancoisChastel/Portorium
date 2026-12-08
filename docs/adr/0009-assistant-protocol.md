# 0009. Text to finding, called by the core; the streaming assistant protocol later

- Status: accepted
- Date: 2026-12-08 (revised before release)

## Context

Officers want AI to help them record findings fast, without a chat: one sentence in, a proposed,
pre-filled finding out. Separately, the legal and data assistants stream progress, text, citations
and artefacts, each in its own format, and a common streaming protocol would let a console embed
any of them.

Every AI contribution to a report must be recorded: which plugin, which model version, what it
proposed, what the officer chose.

## Decision

**Text to finding, in 0.2.**
- It is a synchronous plugin capability, declared in the manifest as
  `capabilities: ["text_to_findings"]`.
- **The core calls the plugin** with a short-lived service token, at
  `POST {base_url}/v1/findings/suggest`. It sends the officer's text, the locale, the findings-list
  version and a minimal context: the declaration's lines and the reasons for the inspection.
- The plugin answers with candidates (type, confidence, matched terms, pre-filled fields, line) and
  says whether they came from a model or from a heuristic.
- The core drops unknown types and pre-fills that are not declared fields, records the exchange
  with the inspection, and returns the candidates to the console.
- The console never calls the plugin directly. There is one origin, and every call is recorded.

**The streaming assistant protocol is deferred to 0.3,** with the legal and data assistants'
adapters. When it comes, it will be additive (a manifest field `assistant_protocol: "1"`), and the
core will document the events and provide a conformance check.

## Consequences

- Text to finding works with any plugin that implements one small endpoint. A plugin can work
  without a model by using its heuristic.
- The core sees every text an officer sends for suggestions. That text belongs to the inspection's
  record and is kept with it.
- 0.2 ships no generic assistant integration.

## Alternatives considered

- **The client calls the plugin with a delegated token.** It keeps the core out of the loop, but
  then the core cannot record what was proposed, and the console needs a second origin.
- **A chat for findings.** Rejected by the maintainer: slower, and harder to keep within the
  findings list.
- **Building the streaming protocol in 0.2.** With no chat for findings, 0.2 has no consumer for it.
