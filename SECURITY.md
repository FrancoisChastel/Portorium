# Security policy

Portorium decides which customs declarations are controlled. A weakness in it can let a trader
predict or avoid a control, or let someone alter the record of a decision. Reports are taken
seriously.

## Supported versions

| Version | Supported |
|---|---|
| 0.1.x | Yes, on a best-effort basis. This is a pre-release line. |
| Earlier | No |

Portorium is alpha software and has not been deployed in production. Fixes land on `main` and in the
next 0.1.x release. There are no backports yet.

## Reporting a vulnerability

Report privately, through GitHub's private vulnerability reporting:

1. Open <https://github.com/FrancoisChastel/Portorium/security/advisories/new>, or go to the
   repository's **Security** tab and choose **Report a vulnerability**.
2. Describe the problem as set out below.

**Do not open a public issue, pull request or discussion for a security problem,** and do not
disclose it elsewhere until a fix is available.

### What to include

- The version or commit you tested.
- How the service was configured, as far as it matters: `PORTORIUM_ENV`, `PORTORIUM_AUTH_MODE`, the
  database, any plugins. Never include real secrets, tokens or declaration data.
- What an attacker can do, and what they need to start with (no account, an account with a given
  role, a registered plugin, database access).
- Steps to reproduce, or a proof of concept.
- Any fix or mitigation you have in mind.

### What to expect

The project has a single maintainer, so these are intentions, not guarantees:

| Step | Target |
|---|---|
| Acknowledgement of the report | Within 7 days |
| First assessment (accepted, need more information, or not a vulnerability) | Within 30 days |
| Fix | Depends on severity and complexity; you are kept informed through the advisory |

When a fix is released, the advisory is published and credits you unless you prefer otherwise.
Please allow a reasonable time for a fix before any public disclosure.

### In scope

- The code in this repository: the API service, the decision kernel, the migrations, the container
  image and the example plugin.
- The plugin contract, where the weakness is in what the core does or accepts.

A vulnerability in a plugin that lives in another repository should be reported to that plugin's
maintainers.

## Security model

This section summarises what the service is designed to guarantee. A report showing that one of
these does not hold is a valid vulnerability.

### Authentication

- Every route requires a bearer token, except `GET /health`, `GET /ready`,
  `GET /.well-known/jwks.json`, `GET /.well-known/report-keys.json`, `GET /v1/console/config` and
  the built console's files under `/console/`. In development mode only, the interactive
  documentation (`/docs`, `/redoc`, `/openapi.json`) is served without a token too; it is not
  served when `PORTORIUM_ENV=production`.
- With `PORTORIUM_AUTH_MODE=oidc`, tokens come from the administration's identity provider. The
  service verifies signature, issuer, audience and expiry against the provider's JWKS.
- Accepted algorithms are pinned: RS256 or ES256 for identity-provider tokens, RS256 for tokens the
  platform issues. `none` is never accepted. A token without `exp` is rejected. A token whose
  algorithm is not accepted is refused before any key is looked up.
- The provider's key set is cached. A token naming an unknown key makes the service fetch the key
  set again at most once every 60 seconds.
- A subject (`sub`) longer than 256 characters is refused.
- Every request refused with 401 or 403 is logged at warning level with its request id, method,
  path and, when the caller was authenticated, the subject. The token is never logged.
- A token may carry an office claim (`PORTORIUM_OIDC_OFFICE_CLAIM`, `office` by default). A token
  without it has no office restriction. A token whose claim is present but is not a plain office
  code (a list, a number, a code with spaces) is refused, so a claim that cannot be read never lifts
  the restriction. A token delegated by a user carries the user's office.
- `PORTORIUM_AUTH_MODE=dev` accepts HS256 tokens signed with a shared secret. It exists for
  evaluation and tests, and the service refuses to start with it when `PORTORIUM_ENV=production`.
- Development sign-in, `POST /v1/dev/sign-in`, hands out a token for any role without a password,
  for the console's development sign-in page. The route exists only when
  `PORTORIUM_DEV_SIGN_IN=true`, `PORTORIUM_ENV=development` and `PORTORIUM_AUTH_MODE=dev` are all
  set, the service logs a warning at startup when it does, and production refuses
  `PORTORIUM_DEV_SIGN_IN=true`. Never enable it on a service that someone else can reach. Like
  `portorium dev-token`, it refuses roles that may not be held together (`403 role_conflict`,
  ADR 0014) rather than hand out a token every route would refuse.
- `GET /v1/console/config` needs no token. It tells the console whether development sign-in is
  offered, and nothing else.

### Authorisation

- Authorisation is enforced in the API layer, on every route, from a static table that maps roles to
  permissions. An unknown role grants nothing.
- Separation of duties is checked on identity, not on role. The person who created or submitted a
  rule version cannot approve or resume it. The person who created a policy, a taxonomy or a
  settings version cannot approve it, so a change to the deployment settings (its checklists,
  inspection sections and report language shape signed reports) needs two administrators. Holding
  both roles does not get around the check. On PostgreSQL, a constraint also refuses a policy,
  taxonomy or settings version approved by its author, and a rule version approved by its author
  or its submitter, whatever writes it.
- Only the author of a draft rule version can edit it, so nobody can rewrite someone else's draft
  and then approve what is in fact their own work.
- A published rule version, an approved policy, an approved taxonomy or approved settings never
  change. A change is a new version that goes through approval again.
- A decision has three views. `decisions:read` shows the outcome: channel, control type, policy
  version. `decisions:inspect` also shows how it was reached: the declaration snapshot, the
  baseline, the rule hits, the signals, the plugin calls and the random draw. The `integrator` role
  (a connector that can submit any declaration it likes) has only the first, so it never sees
  which rule fired or the draw. It does learn the outcome of what it submits, and for a
  declaration nothing else raises, that outcome follows the draw: keep connector accounts to
  machines (see the checklist and ADR 0014).
- Officers (`verifier`) have `decisions:instruct` instead of `decisions:inspect`. It shows the
  outcome, the rule hits with their triggers, the signals that met a threshold and the services
  that failed, and hides the draw: no baseline, basis, draw, seed, or recommendation of a reason
  (ADR 0013). It takes precedence on every route that returns a decision, and a token delegated
  by an officer gets it too.
- **No account may be both an officer and able to reveal or shape the draw** (ADR 0014). A token
  whose roles grant `decisions:instruct` together with `decisions:create`, `decisions:inspect`,
  `decisions:verify`, `rules:read`, `rules:write`, `rules:approve`, `rules:pause`,
  `policies:read`, `policies:write`, `policies:approve` or `audit:read` is refused on every route
  with `403 role_conflict`, whether it is a development token, the identity provider's or a
  delegated one. Each of these returns rule or policy content, the full view, the audit log,
  verification, or a decision for a declaration the caller made up, and any of them tells random
  checks apart. With today's roles, `verifier` cannot be combined with any other role. The rule is
  computed from permissions, so a role added later is judged by what it grants. A token is refused
  only once it verifies (an invalid one is a 401). The refusal names the roles and permissions in
  conflict and never the token, and the access log records it in one warning with the subject the
  token verified as, the roles and the permissions. No role is silently dropped, and
  `portorium dev-token` refuses to mint such a role set.
- The officer view does not make random checks undetectable. An outcome stricter than its reasons
  would usually give hints at one, and a controlled declaration shown with no reason is one. A
  person given two accounts, an officer's and another, can put together what each reads; that is
  for the administration's staffing.
- Inspections are written only by officers: `outcomes:record` belongs to the `verifier` role
  alone, and no delegated token carries it. Only the officer who owns an inspection writes to it;
  another officer takes it over with a written reason, which is audited. When an officer's token
  names an office, they open inspections only of declarations lodged there, an inspection of
  another office is not found (to read, take over or write), and lists are limited to the office.
  Reads need `outcomes:read`; a delegated token reads inspections with the owner and the writer of
  every event withheld.
- Only the officer who owns an inspection signs it, and only once nothing blocks it. Any officer
  may revise a signed report within their office, which opens a new draft they own; the report is
  never changed. Reports are read and verified with `outcomes:read`, within the caller's office;
  a delegated token reads them with the officer who signed withheld, and learns which fields a
  verification found different, without their values. The intelligence list needs `rules:read`
  and is refused to anyone holding `decisions:instruct`, that is to officers whatever else they
  hold, and to the tokens they delegate.
- Statistics (`/v1/performance/...` and `/v1/rules/{id}/versions/{v}/performance`) need
  `rules:read` and are refused to anyone holding `decisions:instruct`, like the intelligence list:
  a rule's lift or the control group's base rate would tell an officer where random checks are
  measured. The weighting, the confidence level and the minimum are settings, not request
  parameters.
- The random-check monitor never gives a figure per officer. Each figure is about one cell (the
  network or an office, a control type, random or targeted, and the reports that carry the
  measure) and is shown only if at least five distinct officers signed the reports it counts;
  within each control type, kind and measure, the cells withheld together must also have five
  officers, or the smallest shown cell is withheld too, so that the network row minus the cells
  shown gives no small group away. Offices with fewer than five officers are folded into the
  network row, and the network row needs five. It answers for one calendar month that has ended at
  a time, so no two answers differ by a few inspections. It does not stop an analyst who knows who
  worked where and when from using that knowledge.
- Statistics, the monitor included, are not limited by a token's office claim, unlike reports and
  the intelligence list: an analyst whose token names an office sees the network and every office
  that can be shown. They are aggregates for analysts, never per declaration or per officer.
- An inspection embeds the officer view of its controlling decision, never the full view, whoever
  reads it, and the waiting list carries no reasons, so inspections do not label random checks
  either. Officers are served the oldest waiting declaration with "start next"; opening a chosen
  declaration instead needs a reason, which the audit log records, so that analysts can compare
  direct openings on declarations with and without reasons. A decision never lowers the outcome a
  lower version of the declaration was given (ADR 0015), and an inspection follows the version that
  carries it, so amending a declaration never lowers the control. The officer view shows that a
  control stands, and since which version, whenever it does: never only when it raised the
  outcome, and never what it holds, either of which would tell a random check from an amendment.
- A delegated token never reaches more than its user: its permissions are the user's own,
  intersected with what delegation allows. A token from an officer's account cannot read rules,
  policies, the audit log or verification, and a token delegated by an account whose roles
  conflict, before they were refused, is refused like the account.

### Plugins

- The core shares no secret with a plugin. It signs short-lived RS256 tokens with its own key and
  publishes the public key at `GET /.well-known/jwks.json`.
- A service token (the core calling a signal provider) lives 60 seconds and is bound to one plugin
  by its audience. The API itself rejects service tokens.
- A delegated token (a user calling an assistant) is bound to one plugin, lives
  `PORTORIUM_PLUGIN_TOKEN_TTL_SECONDS` (900 by default) and is read-only: it can read decisions
  (in the view the user's own roles allow), rules, policies, the finding taxonomy and the deployment
  settings that the user's roles allow, and nothing else. It cannot be used to obtain another
  token. Delegated tokens are issued only for plugins of kind `assistant`, and the API stops
  accepting one as soon as its plugin is disabled.
- A plugin's `base_url` host must be in `PORTORIUM_PLUGIN_ALLOWED_HOSTS` when that list is set. In
  production an empty list means no plugin can be registered, and a `base_url` must use `https`.
  Both are checked when a manifest is registered and again before every call, so tightening the
  allowlist takes effect without touching the registry. The core does not follow redirects when it
  calls a plugin.
- A plugin starts disabled and is enabled explicitly, with a reason. Replacing the manifest of an
  enabled plugin disables it again.
- A plugin that times out, fails or returns an invalid answer never fails a decision. The failure is
  recorded on the decision. The same holds for a plugin whose stored manifest no longer validates or
  whose address is no longer allowed: it is skipped and recorded. Signals a plugin did not declare
  in its manifest are dropped.
- `timeout_ms` bounds the whole call to a plugin (connection, headers and body). An answer larger
  than 1 MB, or one sent with a `Content-Encoding`, is refused without being decompressed.

### Random control group

- Selection is `HMAC-SHA256(seed, declaration id)` compared with the sampling rate. Without the seed
  a selection cannot be predicted, and resubmitting or amending a declaration does not change its
  draw. Each version is compared with the rate of its own segment under the policy it is decided
  with, so an amendment that moves a declaration to a segment with a lower rate can leave that
  version unselected. It cannot lower the version's outcome, though: every version is held at the
  strictest channel and control type its lower versions were given (ADR 0015), so an amendment
  neither escapes a control nor tells the declarant what a rule tests. Statistics keep a
  declaration in the control group once any of its versions was selected, at its first selected
  version, and the amendments made after a control channel can be listed for analysts. See the
  known limits.
- Versions of a declaration are decided in order (`409 version_out_of_order` for a lower one), one
  at a time under the audit chain's lock, so the lower versions a decision was held at never
  change afterwards; verification derives the standing again from them.
- The seed is a secret of at least 32 bytes. A decision records the seed's public identifier
  (`PORTORIUM_SAMPLING_SEED_ID`), never the seed.
- Declaration identifiers are restricted to plain ASCII letters, digits and `. _ / : -`, so an
  identifier cannot be varied with whitespace or invisible characters to obtain another draw or a
  second decision.

### Audit log

- Every state change writes an audit entry in the same database transaction as the change.
- Each entry stores the SHA-256 hash of the previous entry's hash and its own content. Altering or
  removing an entry breaks the chain, and verification reports the first invalid entry.
- The application has no path that updates or deletes an audit entry.
- The audit entry of a decision records hashes of its declaration snapshot, its result, its
  evaluated rule versions and its plugin calls, together with its outcome, policy version and seed
  identifier. The entries of a policy, a taxonomy, a settings version and a rule version record a
  hash of their content. `POST /v1/decisions/{id}/verify` compares the stored rows with those
  hashes before it replays the decision, so a row rewritten consistently with itself is still
  reported as a mismatch. It also derives the decision's rows in the decision index again and
  reports any index row that is missing, extra or different. Statistics read the index without
  verifying each decision, so an index row changed by someone who owns the tables skews them until
  that decision is verified.
- On PostgreSQL, triggers refuse:
  - any `UPDATE`, `DELETE` or `TRUNCATE` on the audit log and on decisions;
  - any `UPDATE`, `DELETE` or `TRUNCATE` on the decision index (`rule_sets`, `decision_facts`,
    `decision_rule_hits`, `decision_signal_scores`), whose rows foreign keys also tie to existing
    decisions;
  - any `DELETE` or `TRUNCATE` on rule versions, policy versions, taxonomy versions and settings
    versions;
  - any change to the content of a rule version that has left draft;
  - any change to a policy document, and any change to a taxonomy or settings document, even in
    draft;
  - a policy, taxonomy or settings status change other than draft to active, draft to rejected
    and active to superseded;
  - a rule status change other than draft to in review, in review to active or rejected, active
    to paused and back, and active or paused to superseded or retired, so no version returns to
    draft or is published without review;
  - rewriting the review of a policy, taxonomy or settings version, or the submission or the
    review of a rule version: each is written once, by the move that records it;
  - inserting a policy, taxonomy or settings version other than as a draft without a review, or a
    rule version other than as a draft without a submission or a review, so none can be written
    directly as active;
  - any `UPDATE`, `DELETE` or `TRUNCATE` on an inspection's events, and an event that does not
    follow the last one or does not name its hash;
  - creating an inspection other than open and empty, changing what it was opened on, changing it
    without appending an event (its head moves only forward, to the last event stored), any change
    to a signed inspection or event added to one, and deleting or truncating inspections;
  - moving an inspection to `signed` other than from `open`, without `closed_at`, or without its
    report at the same head;
  - any `UPDATE`, `DELETE` or `TRUNCATE` on signed reports; a report inserted while its inspection
    is already signed, or whose inspection is not signed at the report's head when the transaction
    commits (a deferred constraint trigger); and a report that does not name its inspection's
    `signed` event, is not of what the inspection was opened on, or is not its declaration's next
    revision superseding the last.

  An inspection's events form a hash chain of their own, which every read verifies: the chain must
  end at the inspection's head, and its first event and every take-over must be the events whose
  hashes the audit log recorded, and so must its `signed` event. An inspection that fails any of
  these is refused (`409 inspection_unreadable`) and logged, and `GET /v1/inspections/{id}/events`
  says where its chain breaks. Drafting an inspection is not written to the audit log: only
  opening (of a first draft or of a revision), taking over and signing are.

  **Before signing, the chain proves order and integrity, not authorship.** Its hashes are not
  keyed, so whoever can write the tables with the service's role can append an event in the
  owner's name, chain it and move the head, and the draft verifies. What it cannot do unseen is
  change or remove an event already written, rewrite the chain from its start, or change its owner
  without the audit log. Signing puts the head of the chain in the report, signs the report's hash
  with the platform key and records it in the audit log; from then on the whole draft is bound.

  **What a report's signature proves, and what it does not.** A signed report's hash covers its
  content, the head of its inspection's chain, the hash of every frozen input, and the hashes of
  the taxonomy and settings documents and the renderer version it is worded with. The signature
  is a compact JWS by the platform key, which anyone can check with
  `GET /.well-known/report-keys.json` (`docs/report-signatures.md`). The keys it is checked with
  are configuration, never a table: the current key, `PORTORIUM_REPORT_RETIRED_KEYS` and
  `PORTORIUM_REPORT_LOST_KEY_IDS`. Someone who owns the tables but holds no trusted private key
  cannot make a changed report, frozen input, audit entry, inspection event or taxonomy or settings
  document verify as `reproduced` in `POST /v1/reports/{id}/verify`: a key id the configuration
  does not know is a `mismatch`, and the most they can obtain is `key_unavailable`, by naming a
  key the operator declared lost. Reading a report checks its hashes, its documents and its
  signature too, and refuses one that fails (`409 report_unreadable`). The signature does not
  prove that what the officer recorded is true, nor who wrote each draft event (above), and
  `signed_at` is the server's clock, not a trusted timestamp. Anyone holding a trusted private key
  can sign a report of their own: keep `PORTORIUM_SIGNING_KEY_PEM` out of the database's reach,
  and the retired key set where database administrators cannot write.

  CHECK constraints hold even with the triggers switched off:
  - on policy, taxonomy and settings versions: a known status; a reviewer and a review time out
    of draft (and, for a policy, a reviewer's name that is not empty, and no review in draft); and
    a reviewer other than the author for an active or superseded version;
  - on rule versions: a known status; a submitter, with a name that is not empty, and a
    submission time out of draft, and none in draft; a reviewer, with a name that is not empty,
    and a review time once reviewed, and no review in draft or in review; and a reviewer other
    than the author and the submitter for an active, paused, superseded or retired version.

  A rejected version may name its author, who can withdraw their own work. A review time is not
  compared with the creation time. The guards on policy and rule versions came with migration
  0007, which checks the rows a database already holds and stops the upgrade, changing nothing,
  if any breaks a constraint; it also stops, rather than waiting, when it cannot lock both tables
  within 10 seconds (see `CHANGELOG.md`).

  See the limits below for what these triggers do not protect against.

### Data handling

- Requests larger than `PORTORIUM_MAX_REQUEST_BYTES` are refused.
- A declaration's document references must be stable identifiers of a file, never capability URLs
  (pre-signed or tokenised links): a reference is stored for ever with the decision and sent to
  every signal provider. A reference is refused when it contains a user name or password, a query
  string or a fragment, or when its scheme is not in `PORTORIUM_DOCUMENT_REFERENCE_SCHEMES`. The
  core stores and forwards references; it never fetches them. A plugin that does follows the
  checklist in `docs/plugins.md`.
- NUL characters are refused in every text field of a declaration.
- Error responses carry a stable code and a message. They never contain exception text or stack
  traces.
- Logs never contain tokens, secrets or full declarations.
- No secret is stored in the repository. Settings are read from the environment and validated at
  startup; an invalid configuration stops the service.

### Known limits

These are properties of version 0.1, stated so that nobody relies on more than the code does.

- **A role that owns the tables can rewrite history.** The hash chain is not keyed and is not
  anchored outside the database, and the PostgreSQL triggers can be disabled or dropped by the role
  that owns the tables. Such a role can change rows, recompute every hash that binds them and leave
  a database that verifies. The triggers and the chain protect against the application's own code
  paths, against a query injected through the application, and against casual edits; they do not
  protect against a database owner. Mitigations, neither of which is built in: run the migrations
  as an owner role and the service as a separate role that has only `SELECT`, `INSERT` and the
  `UPDATE` it needs; and record the audit head (`GET /v1/audit/verify` plus the latest entry's
  hash) somewhere outside the database on a schedule, so a rewritten chain no longer matches.
- **No rate limiting and no circuit breaker.** The service does not limit request rates, and it
  keeps calling a plugin that keeps failing. Put rate limiting at the gateway.
- **A slow plugin delays decisions.** Each decision waits for every enabled signal provider, up to
  that provider's `timeout_ms`. A plugin that never answers costs its full timeout on every
  decision until it is disabled. A plugin that answers very slowly can also keep a worker thread
  busy for some time after its deadline has passed; the decision itself does not wait for it.
- **Rule approval and policy approval are not serialised against each other.** A rule checked
  against policy version N can be approved just after version N+1 took effect, and so become active
  with a channel or control type the active policy does not define. The engine does not apply such
  a hit; it reports it in the decision's `warnings`.
- **Retiring a rule needs one approver.** Retiring only ever removes a control, but it is a single
  person's decision. So is pausing.
- **Pausing or retiring a rule that other rules reference** makes those references unknown, and a
  rule whose condition depends on an unknown reference does not fire. The API does not warn about
  it.
- **A declaration lodged again under a new identifier gets a new draw, and no standing.** Since
  ADR 0015 an amendment can still unselect a version (selection is not sticky) but no longer lowers
  its outcome. A declarant who sees a control can instead have the declaration invalidated and
  lodge it again under another identifier: the core cannot link the two, so the new declaration is
  decided afresh. In the declaration system, do not invalidate a declaration once a control has
  been notified until the control has been performed, as the Union Customs Code defers
  invalidation until the examination has taken place (Article 174(1)). A connector-supplied link
  to the declaration replaced could carry the standing across; it would need an ADR.
- **Decisions an old instance takes are not held.** Verification derives the standing again for
  every decision an engine that holds stored (engine version `0.2.0.dev0` or later), so one
  stored without its standing is a mismatch; the engine version is bound by the decision's audit
  entry. A decision recorded by a 0.1 engine is not checked, since 0.1 never held. So an instance
  of 0.1 still deciding after the upgrade would store amendments that lower an outcome, and
  verification would not report them: stop every instance before upgrading, as the upgrade notes
  say.
- **Writes are serialised.** Every audited state change appends to the audit log, which takes a
  lock on one row. Throughput of audited writes, including decisions, is bounded by it. Drafting an
  inspection is recorded in the inspection's own chain and takes only that inspection's lock.
- **An inspection's draft does not prove who wrote each event before it is signed.** Its chain
  is not keyed: a writer with the service's role can append an event in the owner's name. Changing
  or removing what was written, rewriting the chain from its start, or a take-over without its
  audit entry is detected. Signing binds the head of the chain.
- **The interactive documentation is open in development mode.** `/docs`, `/redoc` and
  `/openapi.json` need no token when `PORTORIUM_ENV=development`.
- **A delegated token cannot be revoked on its own.** It stays valid until it expires or its plugin
  is disabled, and it carries the roles the user had when it was issued.
- **One platform signing key at a time.** Changing `PORTORIUM_SIGNING_KEY_PEM` invalidates every
  platform token at once. Reports signed before keep verifying only if the old public key was
  added to `PORTORIUM_REPORT_RETIRED_KEYS` first; otherwise they become a `mismatch`
  (`unknown_key`). The procedure is in `docs/report-signatures.md#rotating-the-key`. A key
  declared lost (`PORTORIUM_REPORT_LOST_KEY_IDS`) cannot tell its reports from forgeries that name
  it: both answer `key_unavailable`. The core does not compare a report's `signed_at` with its
  key's `retired_at`, since `signed_at` is not trusted time; after a key leaks, reports it signs
  cannot be told from earlier ones.
- **The identity provider's key set may be fetched over plain HTTP** if `PORTORIUM_OIDC_JWKS_URL`
  says so. Use an `https` URL.
- The service does not terminate TLS.

## Hardening checklist for operators

Before a deployment handles real declarations:

- [ ] **Production mode.** Set `PORTORIUM_ENV=production`. The service then refuses development
      sign-in, a non-PostgreSQL database and a missing signing key.
- [ ] **PostgreSQL, with two roles.** Apply migrations with `portorium db upgrade` as a role that
      owns the tables; this also installs the triggers that protect the audit log, decisions, the
      decision index, rule versions, policy versions, taxonomy versions, settings versions,
      inspections, their events and their reports. Run the service as a different role that does
      not own them and has only the grants it needs (those of inspections and reports are listed
      in `docs/inspections.md` and `docs/reports.md`). Opening an inspection locks a decision
      row (`SELECT ... FOR NO KEY UPDATE`), which PostgreSQL allows only with `UPDATE` on a column
      of `decisions`: grant `UPDATE (id) ON decisions`; the triggers still refuse every update. A
      role that owns the tables can remove the triggers. Restrict who else can connect to the
      database, and back it up.
- [ ] **Rotate the signing key with its retired set.** Before replacing
      `PORTORIUM_SIGNING_KEY_PEM`, add the current public key, with its `retired_at`, to
      `PORTORIUM_REPORT_RETIRED_KEYS`, kept in a file or secret database administrators cannot
      write; never remove a retired key while its reports must verify. See
      `docs/report-signatures.md#rotating-the-key`.
- [ ] **Anchor the audit log outside the database.** On a schedule, store the latest audit entry's
      sequence number and hash somewhere the database administrators cannot write. Compare on the
      next run.
- [ ] **A real identity provider.** Set `PORTORIUM_AUTH_MODE=oidc` with `PORTORIUM_OIDC_ISSUER`,
      `PORTORIUM_OIDC_AUDIENCE` and `PORTORIUM_OIDC_JWKS_URL`. Point `PORTORIUM_OIDC_ROLES_CLAIM` at
      the claim that carries roles, and `PORTORIUM_OIDC_OFFICE_CLAIM` at the one that carries an
      officer's office, if your provider has one. Do not set `PORTORIUM_DEV_AUTH_SECRET` or
      `PORTORIUM_DEV_SIGN_IN`.
- [ ] **Roles.** Give each person the fewest roles they need. Make sure rule authors and rule
      approvers are different people in practice, and that at least two people can approve a policy.
      The service refuses any account that combines `verifier` with another role
      (`403 role_conflict`, ADR 0014), and the refusal covers that account's other work too; give
      such people two accounts, and only if they need both. Watch the access log for
      `role_conflict` refusals after changing role assignments in the identity provider.
- [ ] **Your own signing key.** Generate an RSA key (`openssl genrsa 2048`) and provide it as
      `PORTORIUM_SIGNING_KEY_PEM` from a secret store. Never reuse a key from an example.
- [ ] **Your own sampling seed.** Generate it (`openssl rand -hex 32`), provide it as
      `PORTORIUM_SAMPLING_SEED` from a secret store, and label it with `PORTORIUM_SAMPLING_SEED_ID`.
      Limit who can read it: whoever holds the seed can predict selections.
- [ ] **Seed rotation.** When you replace the seed, change the seed identifier with it. Keep retired
      seeds in the secret store under their identifiers: a past decision can only be verified by a
      service configured with the seed it was drawn with.
- [ ] **TLS at the edge.** Run the service behind a reverse proxy or gateway that terminates TLS,
      and do not expose port 8000 directly. Set `PORTORIUM_PUBLIC_URL` to the external HTTPS URL;
      plugins check it as the issuer of platform tokens.
- [ ] **Plugin allowlist.** List the exact hosts of the plugins you run in
      `PORTORIUM_PLUGIN_ALLOWED_HOSTS`, and serve them over `https`. Run plugins on a network the
      core can reach and the public cannot.
- [ ] **Connector accounts.** Give a connector's service account the `integrator` role and nothing
      else, so that it receives decisions without the reasons behind them. Keep it to machines: it
      learns the outcome of any declaration it submits, which for one nothing else raises follows
      the draw.
- [ ] **Limits at the gateway.** Add rate limiting and request logging at the gateway. Keep
      `PORTORIUM_MAX_REQUEST_BYTES` as low as your declarations allow.
- [ ] **Verification as a routine.** Verify the audit chain and a sample of past decisions on a
      schedule, and alert when either check fails.
- [ ] **Not the evaluation stack.** Do not run `compose.yaml` in production. It uses development
      sign-in and a database password from a local file.
