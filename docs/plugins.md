# Plugins

Portorium's core decides and records. Everything analytical or conversational around it is a
plugin: a separate service, written in any language, released under any licence, deployed on its
own. A plugin joins a deployment by registering a manifest. The core then calls it, or lets users
call it, with short-lived tokens that the core signs.

This document is the contract, version **1**. The types live in
[`src/portorium/plugins/contract.py`](../src/portorium/plugins/contract.py).

## Kinds

| Kind | What it does | How it is called |
|---|---|---|
| `signal_provider` | Scores a declaration while a decision is being made: an ML model, documentary control, a classification or valuation check | The core calls it during `POST /v1/decisions` |
| `assistant` | A conversational service used by officers: legal research, data analysis | The user's client calls it with a token delegated by the core |
| `connector` | Bridges a declaration system to the core | It calls the core's API with its own service account |

An `assistant` may also declare **capabilities**: services the core itself calls, with a service
token, on behalf of an officer's action. There is one, `text_to_findings`
([Text to finding](#text-to-finding)). Only an assistant may declare a capability.

## Manifest

```json
{
  "id": "value-outlier",
  "name": "Value outlier scorer",
  "version": "0.1.0",
  "kind": "signal_provider",
  "base_url": "http://value-outlier:8080",
  "contract_version": "1",
  "description": "Scores how far a declaration's value per kilogram falls below a reference.",
  "license": "AGPL-3.0-or-later",
  "signals": ["low_value_per_kg"],
  "timeout_ms": 1500,
  "health_path": "/health"
}
```

| Field | Rule |
|---|---|
| `id` | Lowercase letters, digits and hyphens; 2 to 63 characters; unique in the deployment |
| `version` | Semantic version of the plugin |
| `kind` | One of the three kinds above |
| `base_url` | Where the core reaches the plugin. In production it must use `https` and its host must be in `PORTORIUM_PLUGIN_ALLOWED_HOSTS`. No credentials, query string or fragment |
| `signals` | Required for a `signal_provider`, forbidden otherwise. Lowercase letters, digits and underscores |
| `timeout_ms` | 100 to 30000, default 2000. The core waits no longer than this for the whole call: connection, headers and body |
| `health_path` | Path the core calls to report the plugin's health |
| `capabilities` | Optional, for an `assistant` only, forbidden otherwise: services the core calls with a service token. `text_to_findings` is the only value; each at most once. A manifest without capabilities is stored, and hashed, exactly as before they existed |

Unknown manifest fields are rejected.

## Lifecycle

1. A `risk_admin` registers the manifest: `POST /v1/plugins`. The plugin starts **disabled**.
2. A `risk_admin` enables it with a reason: `POST /v1/plugins/{id}/enable`.
3. It can be disabled at any time, with a reason: `POST /v1/plugins/{id}/disable`.
4. Replacing its manifest (`PUT /v1/plugins/{id}`) disables it. What was enabled was the previous
   manifest, so the new one has to be enabled again, with a reason.

Every step is written to the audit log, with the manifest's SHA-256. Registering and replacing a
manifest also record its version, kind, address, signals, capabilities and timeout, so a plugin
that will receive officers' sentences (`text_to_findings`) is visible as such in the log. A disabled plugin is never
called and no token is issued for it.

The allowlist and the manifest are checked again before every call. A plugin whose host has left
`PORTORIUM_PLUGIN_ALLOWED_HOSTS`, or whose stored manifest no longer validates, is not called; the
decision records it with status `error`.

## Signal providers

During a decision the core calls every enabled signal provider in parallel:

```http
POST {base_url}/v1/signals
Authorization: Bearer <service token>
Content-Type: application/json

{
  "contract_version": "1",
  "request_id": "5f0c…",
  "declaration": { "declaration_id": "D-2026-000001", "version": 1, "...": "..." }
}
```

`declaration` is the canonical model in
[`src/portorium/declarations/models.py`](../src/portorium/declarations/models.py).

Since 0.2 it includes `documents`, the documents lodged with the declaration: kind, number, date,
issuer, a `reference` URI and a SHA-256 (see
[architecture.md](architecture.md#the-declarations-documents)). The list is empty when there are
none. The core sends the reference, not the file; a plugin that needs the file fetches it from the
declaration system. This is an additive change within contract version 1, so a plugin must ignore
request fields it does not read. Stored files and documentary control are planned for 0.3.

The plugin answers:

```json
{
  "contract_version": "1",
  "model_version": "value-outlier-0.1.0",
  "signals": [
    {
      "name": "low_value_per_kg",
      "score": 0.82,
      "summary": "Value per kilogram is 71% below the reference for HS chapter 64.",
      "explanations": [
        { "label": "Declared value per kg", "detail": "1.45" },
        { "label": "Reference value per kg", "detail": "5.00" }
      ]
    }
  ]
}
```

Rules for the answer:

- `score` is between 0 and 1. Higher means more reason to control. It is not a probability unless
  the plugin says so in its own documentation. `-0.0` is read as `0.0`, and `NaN` or an infinity
  does not match the contract.
- A plugin may only return signals it declared in its manifest. Others are dropped and noted on the
  decision.
- Unknown fields are ignored, so a plugin can add information without breaking an older core.
- The plugin must be free of side effects for a given request: the core may call it again.
- The core sends `Accept-Encoding: identity`. An answer that carries a `Content-Encoding`, or is
  larger than 1 MB, is treated as an invalid response.

The core refers to a signal as `<plugin id>.<signal name>`, for example
`value-outlier.low_value_per_kg`. That is the name a decision policy uses in a threshold; see
[decision-policy.md](decision-policy.md).

### Proposed findings

Since 0.2, a signal provider may also propose findings for the inspection of the declaration, in
an optional `proposed_findings` list. This is an additive change within contract version 1: an
older core ignores the field, and a plugin that does not send it changes nothing.

```json
{
  "contract_version": "1",
  "model_version": "value-outlier-0.2.0",
  "signals": [{ "name": "low_value_per_kg", "score": 0.82 }],
  "proposed_findings": [
    {
      "type": "VAL.001",
      "prefill": { "declared_value": "10000", "estimated_correct_value": "35000" },
      "line_no": 1,
      "confidence": 0.7,
      "rationale": "Value per kilogram is 71% below the reference for HS chapter 64."
    }
  ]
}
```

| Field | Rule |
|---|---|
| `type` | Required. A finding type code of the administration's finding taxonomy ([outcomes.md](outcomes.md)), for example `VAL.001`: 1 to 32 printable ASCII characters |
| `prefill` | Optional. Values for the type's fields, by field name: at most 40, names of 1 to 64 printable ASCII characters, values a string of at most 2,000 characters or a number between -10^15 and 10^15 (`true` is not a number). Send larger or more precise numbers as strings, such as `"35000.50"`. The line goes in `line_no`, not here |
| `line_no` | Optional. The declaration line the finding is about, 1 to 999, for a line-level type |
| `confidence` | Optional. Between 0 and 1; `-0.0` is read as `0.0` |
| `rationale` | Optional. Why the plugin proposes it, at most 1,000 characters |

Proposals are advice, so they never cost the answer its signals. Each proposal is checked on its
own: one that breaks these rules is dropped and the others are kept, and so is the answer. At most
20 are kept. The call record then says how many were dropped and why, in `proposals_dropped` and
`proposals_problem` (for example `"1 proposed finding did not match the contract."`); both are
absent when nothing was dropped. A `proposed_findings` that is not a list is dropped as one.

What the core does with them:

- **They are stored with the decision, in the plugin's call record**
  (`plugin_calls[].proposed_findings`), never in the decision's result. Replay does not read
  them, so they cannot change how a decision verifies. The decision's audit entry hashes the call
  records (`plugin_calls_sha256`), so a proposal changed afterwards is reported as a mismatch. A
  call without proposals is stored exactly as before, and call records stored before 0.2 read as
  having none.
- **They are advice.** Nothing a plugin proposes is recorded as a finding until an officer
  confirms it. When an inspection of the decision is opened, the proposals are checked against
  the finding taxonomy in force then and copied into the inspection. A proposal of a type the
  taxonomy does not have is dropped, and so is a pre-filled value for a field the type does not
  declare or that does not fit the field. Everything dropped is recorded in the inspection. See
  [inspections.md](inspections.md#automatic-findings).
- **Only the full view of a decision shows them**, inside its plugin calls. Officers see them in
  the inspection, never in the officer view of the decision.

### What a signal can and cannot do

A signal never decides. The policy states at which score a signal warrants which channel, and a rule
hit at the same channel takes precedence. Scores from different plugins are never averaged.

### Failure

A plugin that times out, returns an error or returns a body that does not match the contract does
not fail the decision. The decision proceeds without that plugin's signals, and records:

- one entry per plugin called, with its status (`ok`, `timeout`, `error`, `invalid_response`),
  duration and model version;
- the list of signals the policy relies on that were not supplied.

Operators can see from any stored decision exactly which plugins contributed to it.

## Text to finding

An officer writes one sentence about what the inspection found ("two cartons short on line 1",
"invoice looks 40% too cheap for these shoes"). The core asks the text-to-finding plugin which
finding types of the findings list it describes, records the exchange in the inspection, and gives
the officer the candidates. A candidate becomes a finding only when the officer adds it
([inspections.md](inspections.md#suggestions)). The decision to call the plugin from the core,
not from the client, is [ADR 0009](adr/0009-assistant-protocol.md).

**The plugin.** An `assistant` whose manifest declares `"capabilities": ["text_to_findings"]`, as
in [`examples/manifests/text-to-finding.json`](../examples/manifests/text-to-finding.json). The
core calls it only for `POST /v1/inspections/{id}/suggest`.

- **Exactly one** enabled plugin may serve text to finding. With none, a suggestion is refused
  with `409 text_to_finding_unavailable`; with several, with `409 text_to_finding_ambiguous` and
  the plugins' ids in `details`, and none is called: an administrator disables all but one. An
  officer's sentence never goes to a plugin nobody chose for it.
- The allowlist and the stored manifest are checked again before every call, as for a signal
  provider. A plugin that cannot be called (`invalid_manifest`, `address_not_allowed`) is not
  called, and the suggestion is recorded with status `error` and that reason.
- The core waits no longer than the manifest's `timeout_ms` for the whole call (the example
  manifest says 12,000). No database connection is held while it waits.
- Each officer may ask at most `PORTORIUM_SUGGEST_PER_MINUTE` times a minute (20 by default, per
  core instance), so a plugin that calls a model sees a bounded rate per officer.

**The request.** `POST {base_url}/v1/findings/suggest`, with a service token (`sub`
`portorium-core`, `aud` the plugin id, 60 seconds), `Accept-Encoding: identity`:

```json
{
  "contract_version": "1",
  "request_id": "0b6c9f9e-3f0e-4c55-9a8e-4d6f0f1e2a7d",
  "text": "Line 1 looks too cheap: invoice says 10000, we found 15000.",
  "locale": "en",
  "findings_list": {
    "version": 3,
    "sha256": "5a626609d207108b8f0af25c4d1820b54f82930768117076f5ae76168baa291f",
    "document": { "languages": ["en", "fr"], "categories": ["..."], "types": ["..."] }
  },
  "context": {
    "lines": [
      { "line_no": 1, "hs_code": "64039900", "description": "Leather footwear",
        "customs_value": "10000", "gross_weight_kg": "500", "origin_country": "VN",
        "quantity": "1000", "unit": "pair" }
    ],
    "reasons": [
      { "kind": "rule", "title": "Footwear, chapter 64" },
      { "kind": "signal", "signal": "ml-scorer.p_fraud" }
    ]
  }
}
```

| Field | What the core sends |
|---|---|
| `contract_version` | `"1"` |
| `request_id` | The core's request id, a UUID |
| `text` | The officer's text, 1 to 1,000 characters, without control or bidirectional characters |
| `locale` | The officer's BCP 47 tag, as their client gives it: `en`, `fr`, `fr-CH` |
| `findings_list.version` | The findings-list version **the inspection was opened with**, not necessarily the active one |
| `findings_list.document` | That version's whole document, as the core stores it. The plugin's service token cannot read the core, so the list travels with every request |
| `findings_list.sha256` | The core's `document_sha256` of that document: the SHA-256 of its canonical JSON (`json.dumps(document, sort_keys=True, separators=(",", ":"))`, ASCII escaping), as `GET /v1/taxonomies` gives it |
| `context.lines[]` | The snapshot's lines, under the names of the canonical `LineItem`: `line_no`, `hs_code`, `description`, `customs_value`, `gross_weight_kg`, `origin_country`, `quantity`, `unit`. Amounts are decimal strings; a field the line does not have is left out |
| `context.reasons[]` | The rule and signal reasons the **inspection** shows (those of every version of the declaration up to the one it is on, ADR 0015), each reduced to its `kind` (`rule` or `signal`) and its rule's `title` or its `signal`: the first 100 in the officer view's order, each text cut to 200 characters, as the plugin reads them. A standing is not sent. Never the baseline, the basis, the draw, a rule id, a trigger, a score or a recommendation (ADR 0013) |

Nothing else is sent. The plugin must ignore request fields it does not read.

**Size.** The body is UTF-8 JSON, without escaping non-ASCII characters, so a findings list in
Arabic or Russian travels near its own size; the hash is computed over the document, whatever the
encoding. The plugin caps the body at 2 MB (2 MiB), and so does the core (`MAX_REQUEST_BYTES`):
when the whole declaration would not fit, only its first 20 lines are sent (as many as the
plugin's model reads); when even that would not fit, nothing is sent and the suggestion is recorded
as an `error`, `request_too_large`. The example findings list is about 100 kB, and with it a
declaration of 999 lines with 400-character descriptions still fits whole.

**The answer.**

```json
{
  "contract_version": "1",
  "source": "heuristic",
  "model_version": "heuristic-2",
  "fallback_reason": "no_model_configured",
  "candidates": [
    { "type": "VAL.001", "confidence": 0.87, "matched_terms": ["too cheap"],
      "prefill": { "found_value": 15000 }, "line_no": 1 }
  ]
}
```

| Field | Rule |
|---|---|
| `contract_version` | `"1"`, or absent |
| `source` | Required: `model` or `heuristic` |
| `model_version` | Required, 1 to 120 characters: the model or heuristic that answered |
| `fallback_reason` | Why the heuristic answered: `no_model_configured`, `timeout`, `refusal`, `model_error`, `invalid_model_output` or `busy` (every model worker was in use); `null` or absent when the model answered. A reason the core does not know is not an error: the answer is kept, and the core records `other`, with the plugin's own value in `fallback_detail` when it is plain text (cut to 64 characters) |
| `candidates` | Required, at most 4, best first |
| `candidates[].type` | Required: a finding type code, 1 to 32 printable ASCII characters |
| `candidates[].confidence` | Required, between 0 and 1 (`-0.0` is read as `0.0`) |
| `candidates[].matched_terms` | Optional: strings, the words of the text that matched. The core keeps the first 20, each at most 200 characters of plain text |
| `candidates[].prefill` | Optional: values for the type's fields by field name, as for [proposed findings](#proposed-findings) (at most 40; strings, or numbers within plus or minus 10^15). The line goes in `line_no` |
| `candidates[].line_no` | Optional: the declaration line the candidate is about |

Unknown fields are ignored, at every level. An answer that does not fit these rules (no `source`,
a `fallback_reason` that is not a string, `candidates` not a list or longer than four, not JSON) is an
`invalid_response`; so is one that is compressed or larger than 1 MB. A non-200 status is an
`error`, recorded as `http_<status>` without what the plugin said.

**What the core keeps.** Each candidate is checked on its own against the findings list the
inspection was opened with, with the inspection's own value checks, and what does not fit is
dropped and noted with the candidate's position:

| Dropped | Reason |
|---|---|
| The candidate: it does not have the shape above (a confidence outside 0 to 1, no type, a pre-fill that is neither a string nor a number) | `invalid_candidate` |
| The candidate: the findings list has no such type | `unknown_type` |
| A pre-filled value for a field the type does not declare (a `line_no` among the pre-fills too) | `undeclared_field` |
| A pre-filled value that does not fit its field | `invalid_value` |
| The line: the declaration has no such line | `no_such_line` |
| The line: the type is not about a line | `not_line_level` |
| A matched term with control or bidirectional characters, or longer than 200 characters | `invalid_value`, field `matched_terms` (one entry per term) |
| The matched terms after the twentieth | `invalid_value`, field `matched_terms` (one entry for them all); the candidate and its first 20 terms are kept |

The exchange is then recorded as one event of the inspection, whatever happened: a timeout, an
error or an invalid answer is recorded with no candidates, and the officer is told there is no
suggestion. See [inspections.md](inspections.md#suggestions).

## Tokens

Plugins never share a secret with the core. The core signs RS256 tokens with its own key and
publishes the public key at `GET /.well-known/jwks.json`.

| Token | Issued when | `sub` | `aud` | Lifetime |
|---|---|---|---|---|
| Service token | The core calls a signal provider, or the text-to-finding plugin | `portorium-core` | the plugin id | 60 seconds |
| Delegated token | A user asks for one: `POST /v1/plugins/{id}/token` | the user | the plugin id | 15 minutes by default |

A plugin must verify, on every request: the signature against the core's JWKS, `iss` equal to the
core's public URL, `aud` equal to its own id, and `exp`. A token issued for one plugin is useless
against another.

A signal endpoint (`POST /v1/signals`) and a suggestion endpoint (`POST /v1/findings/suggest`)
must also check that `sub` is exactly `portorium-core`, and refuse anything else. A delegated token
has the right signature, issuer and audience too, but it speaks for a user, and a user must not be
able to obtain scores by calling a signal provider directly, nor suggestions the core does not
record.

Delegated tokens are issued only for plugins of kind `assistant`. A delegated token carries the
user's `roles`. The assistant can use it in two ways:

- to know who it is talking to, without trusting anything the browser says;
- to read context from the core on the user's behalf. A delegated token is **read-only**: it can
  read decisions, rules, policies, the finding taxonomy and the deployment settings that the user's
  roles allow, and nothing else. It cannot create a decision, change a rule, write or approve
  settings, or mint another token. The core stops accepting it as soon as the assistant is
  disabled.

What a delegated token sees of a decision is what its user would see. The core has three views,
and a caller gets the first one its permissions allow:

| View | Contains | Needs |
|---|---|---|
| Officer | `id`, `declaration_id`, `declaration_version`, `decided_at`, `channel`, `control_type`, `reasons` and `services_unavailable` (below) | `decisions:instruct` |
| Full | The summary plus the declaration snapshot, the baseline, the result (basis, rule hits with triggers, signals, random draw), the evaluated rule versions and the plugin calls | `decisions:inspect` |
| Summary | `id`, `declaration_id`, `declaration_version`, `channel`, `control_type`, `policy_version`, `decided_at` | `decisions:read` |

In the officer view, `reasons` lists the rule hits the policy defines, in their stored order, then
the signals that met at least one threshold, by name, then, for a version held at what an earlier
version was given, `{"kind": "standing", "since_version": 1}` (ADR 0015). The standing is listed
whenever there is one, whether or not it raised the outcome, and never says what it holds. A
client should show a reason kind it does not know rather than fail. The `data` of a response
looks like this:

```json
{
  "id": "6f1c…",
  "declaration_id": "D-2026-000001",
  "declaration_version": 1,
  "decided_at": "2026-06-15T09:30:02Z",
  "channel": "orange",
  "control_type": "documentary",
  "reasons": [
    {
      "kind": "rule",
      "rule_id": "R-1A2B3C4D5E",
      "version": 1,
      "title": "Footwear, chapter 64",
      "triggers": [{ "field": "hs.chapter", "op": "equals", "expected": "64", "actual": "64" }]
    },
    { "kind": "signal", "signal": "ml-scorer.p_fraud", "plugin_id": "ml-scorer", "score": 0.5 }
  ],
  "services_unavailable": ["value-outlier"]
}
```

`services_unavailable` names the plugins whose call did not succeed. The officer view never
contains the baseline, the basis, the random draw, the seed, the evaluated rules, the declaration
snapshot, or a reason's recommended channel, control type, mandatory flag or threshold, so an
officer is not told which declarations are random checks (ADR 0013).

Officers (`verifier`) have `decisions:instruct`. Rule authors, rule approvers, administrators and
auditors have `decisions:inspect`. An officer's account may not hold any other role: such a token,
and any token it delegated, is refused with `403 role_conflict` (ADR 0014). `decisions:instruct` takes
precedence in any case, so an assistant acting for an officer receives the officer view, and one
acting for anyone else who may inspect receives the full view. Delegation never adds a permission: the token's
rights are the user's own, restricted to reading.

## Assistants

An assistant is reached by the user's client, not by the core:

1. The client asks the core for a delegated token for the assistant.
2. The client calls the assistant with that token.
3. The assistant verifies it, and may call the core's read API with the same token to fetch the
   decision the user is looking at.

A capability is the exception: the core calls an assistant that declares `text_to_findings`
itself, with a service token, so that every exchange is recorded ([Text to finding](#text-to-finding)).
Such an assistant can still be given delegated tokens for anything else it does; its suggestion
endpoint refuses them.

Version 1 of the contract fixes identity and context access for assistants. It does not yet fix the
conversation protocol itself; a shared streaming event format is planned for 0.3 (see
`ROADMAP.md` and [ADR 0009](adr/0009-assistant-protocol.md)).

## Connectors

A connector is a client of the core. It runs with a service account that has the `integrator` role
in the identity provider, translates each lodged declaration into the canonical model, and calls
`POST /v1/decisions`. That call is idempotent: sending the same declaration version twice returns
the stored decision, and an amendment must carry a higher `version`.

Versions are decided in order ([ADR 0015](adr/0015-a-control-once-ordered-stands.md)). A version
lower than the highest one already decided is refused with `409 version_out_of_order`, whose
`details.highest_version` names it. **The refusal is terminal:** that version can never be decided,
whatever is retried, so drop it, record why, and do not retry it. Lodge the change as a version
higher than `highest_version` if it still applies. A retry of a version already decided is always
answered from what was stored, even if higher versions were decided since; the same version with
other content is `409 declaration_conflict`.

A connector receives the **summary** view of a decision: the channel and the control type, not the
reasons. It can submit any declaration it likes, so showing it the rule hits and the random draw
would let it map the rules and the control group.

## Writing a plugin

Start from [`examples/plugins/value_outlier`](../examples/plugins/value_outlier): a complete signal
provider in one file, including token verification.

Checklist:

- [ ] Verify the token on every request (signature, `iss`, `aud`, `exp`).
- [ ] On a signal endpoint, accept only `sub == "portorium-core"`.
- [ ] Answer uncompressed, in under 1 MB.
- [ ] Answer within your declared `timeout_ms`; the core will not wait longer.
- [ ] Return only signals you declared.
- [ ] Put a model or ruleset version in `model_version`, and change it whenever behaviour changes.
- [ ] Keep jurisdiction-specific knowledge (law, tariff, language) in your own configuration.
- [ ] Ignore request fields you do not read; new optional fields arrive within a contract version.
- [ ] Expose a health endpoint that needs no token.

For a text-to-finding plugin, also:

- [ ] Declare `"kind": "assistant"` and `"capabilities": ["text_to_findings"]`.
- [ ] On `POST /v1/findings/suggest`, accept only `sub == "portorium-core"`.
- [ ] Check that `findings_list.document` hashes to `findings_list.sha256`, and take types,
      fields and search words from that document, never from your own copy.
- [ ] Return at most four candidates, each of a type of that document, with pre-fills only for
      fields the type declares and the line in `line_no`.
- [ ] Say in `source` whether a model or a heuristic answered, and why in `fallback_reason`.
- [ ] Answer within `timeout_ms`, with the heuristic if the model is late.
- [ ] Never log the officer's text or the context.

If your plugin fetches a document's `reference`, the core cannot protect that fetch for you: it
never fetches references itself, and a reference is whatever the connector sent, within the rules
in [architecture.md](architecture.md#the-declarations-documents). Before you fetch one:

- [ ] Fetch only from hosts on your own allowlist.
- [ ] Never fetch from loopback, link-local, cloud metadata or private address ranges, unless your
      configuration explicitly allows a given one. Check the address the host name resolves to, not
      only the name.
- [ ] Do not follow a redirect to another host.
- [ ] When `sha256` is present, verify the file against it, and treat a mismatch as a failure.

## Versioning

- Additive changes (a new optional field) do not change the contract version. This holds in both
  directions: `declaration.documents` was added to the signal request in 0.2 under version 1.
- A breaking change creates contract version 2 on new paths. Version 1 stays supported for at least
  six months after version 2 is released, and the changelog announces the removal date.

## The ecosystem

Portorium was designed around a set of existing services. None is bundled; each keeps its own
repository and licence, and will gain a manifest and, where needed, a thin adapter to this contract.

| Service | Kind | Status against contract v1 |
|---|---|---|
| Machine-learning scorers (supervised, anomaly detection) | `signal_provider` | Not yet built |
| Documentary control (reads the attached documents, runs consistency checks) | `signal_provider` | Adapter planned; needs asynchronous results, see below |
| HS classification check | `signal_provider` | Adapter planned |
| Valuation check | `signal_provider` | Adapter planned |
| Legal assistant (questions answered from a jurisdiction's customs law) | `assistant` | Adapter planned |
| Data assistant (questions answered from the customs data warehouse) | `assistant` | Adapter planned |
| Text to finding (one sentence in, candidate findings out; a keyword heuristic built from the findings list, and a model when the operator enables one) | `assistant` with `text_to_findings` | Built against this contract; private for now. Its manifest is [`examples/manifests/text-to-finding.json`](../examples/manifests/text-to-finding.json) |
| Declaration-system connectors | `connector` | ASYCUDA World planned first |

## Known limits of version 1

- Signal providers are called synchronously within the decision. A service that needs minutes
  (document extraction) cannot yet deliver a late signal that re-evaluates a decision.
- A signal is a score with explanations. Structured findings travel beside it, as proposals that
  an officer confirms or rejects during the inspection; they never change the decision.
- There is no event feed for plugins to subscribe to.
- There is no user-interface extension point, because there is no console yet.

These are tracked in `ROADMAP.md`.
