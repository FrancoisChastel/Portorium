# 0009. Text to finding, called by the core; the streaming assistant protocol later

- Status: accepted
- Date: 2026-12-08 (revised before release, and again with phase P9)

## Context

Officers want AI to help them record findings fast, without a chat: one sentence in, a proposed,
pre-filled finding out. Separately, the legal and data assistants stream progress, text, citations
and artefacts, each in its own format, and a common streaming protocol would let a console embed
any of them.

Every AI contribution to a report must be recorded: which plugin, which model version, what it
proposed, what the officer chose.

## Decision

**Text to finding, in 0.2.**
- It is a synchronous plugin capability, declared in the manifest of an `assistant` as
  `capabilities: ["text_to_findings"]`. Only an assistant may declare a capability, and exactly one
  enabled plugin may serve text to finding: with several, the core calls none
  (`409 text_to_finding_ambiguous`) until an administrator leaves one.
- **The core calls the plugin** with a short-lived service token (`sub` `portorium-core`, `aud`
  the plugin id, 60 seconds), at `POST {base_url}/v1/findings/suggest`, with `contract_version`
  `"1"` in the body. It sends the officer's text, the locale, **the whole findings list** the
  inspection was opened with, with its version and the core's `document_sha256` of it, and a
  minimal context: the declaration's lines and the reasons of the officer view. The list travels
  with every request because the plugin's service token cannot read anything from the core; the
  hash lets the plugin check it and cache what it derives from it.
- The plugin answers with at most four candidates (type, confidence, matched terms, pre-filled
  fields, line), says whether they came from a model or from a heuristic, which model or heuristic
  version answered, and, when the heuristic answered, why: no model configured, a timeout, a
  refusal, a model error, an invalid model output, or `busy` (every model worker was in use, so the
  plugin answered at once rather than queue). A reason the core does not know yet is recorded as
  `other`, with the plugin's value, so that adding one does not cost a plugin its answers.
- The core checks each candidate against that findings list and drops what does not fit (unknown
  types, pre-fills for undeclared fields or with invalid values, lines the declaration does not
  have), records the exchange with the inspection as one event, a failed call too, and returns the
  candidates to the console. A candidate becomes a finding only when the officer adds it.
- The console never calls the plugin directly. There is one origin, and every call is recorded.

**The streaming assistant protocol is deferred to 0.3,** with the legal and data assistants'
adapters. When it comes, it will be additive (a manifest field `assistant_protocol: "1"`), and the
core will document the events and provide a conformance check.

## Consequences

- Text to finding works with any plugin that implements one small endpoint. A plugin can work
  without a model by using its heuristic.
- Every request carries the whole findings list, about 100 kilobytes of compact JSON for the
  example list. That is the price of a plugin that needs no access to the core.
- Signed reports count, per text-to-finding plugin, the suggestions made, the candidates offered
  and used, and the fallback reasons (report builder 2), so how much the model or the heuristic
  helped can be measured.
- The core sees every text an officer sends for suggestions. That text belongs to the inspection's
  record and is kept with it.
- 0.2 ships no generic assistant integration.

## Alternatives considered

- **The client calls the plugin with a delegated token.** It keeps the core out of the loop, but
  then the core cannot record what was proposed, and the console needs a second origin.
- **A chat for findings.** Rejected by the maintainer: slower, and harder to keep within the
  findings list.
- **Building the streaming protocol in 0.2.** With no chat for findings, 0.2 has no consumer for it.
