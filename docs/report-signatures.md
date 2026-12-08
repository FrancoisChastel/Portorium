# Report signatures and verification

A signed report ([reports.md](reports.md)) can be checked years later, by the core or by anyone
holding its JSON and the deployment's published keys. This document says exactly what is hashed,
what is signed, which keys are trusted, how to rotate them, and what verification checks.

The implementation is `src/portorium/reports/signature.py` (the JWS), `src/portorium/auth/report_keys.py`
(the trusted keys) and `src/portorium/reports/verification.py` (verification).

## Contents

- [What is signed](#what-is-signed)
- [Canonical JSON](#canonical-json)
- [The signature](#the-signature)
- [Trusted keys](#trusted-keys)
- [Rotating the key](#rotating-the-key)
- [What a signature proves](#what-a-signature-proves)
- [Verification](#verification)

## What is signed

The signed artefact is the **report JSON**: codes and values, never words. Its hash,
`report_sha256`, covers the report's content, the head of its inspection's chain (so every event
of the draft), the hash of every frozen input (`frozen_inputs_sha256`), and the versions and
hashes of the taxonomy and settings documents and the renderer version it is worded with
(`header.versions`).

The **official text** is not signed as text: it is reproducible. Rendering the report with the
renderer version it names (`header.versions.renderer`, kept in `RENDERERS`), the taxonomy and
settings documents whose hashes it holds (`taxonomy_sha256`, `settings_sha256`), in the official
`report_language`, gives the same labels and sentences every time. Verification refuses a report
whose documents no longer have those hashes, so changing a type's label or summary after signing,
even together with its audit entry, is a mismatch (`report.taxonomy`).

## Canonical JSON

Hashes are the SHA-256, in lowercase hexadecimal, of a value's canonical JSON encoded as bytes.
Canonical JSON is what Python's `json.dumps(value, sort_keys=True, separators=(",", ":"))`
writes, with its default `ensure_ascii=True`:

- **Objects:** members sorted by key, comparing keys by Unicode code point (every key in a report
  is ASCII); a comma between members and a colon between a key and its value, with no white space
  anywhere.
- **Arrays:** in order, separated by commas.
- **Strings:** in double quotes. The characters from U+0020 to U+007E are written as they are,
  except `"` and `\`, written `\"` and `\\`. Backspace, form feed, line feed, carriage return
  and tab are written `\b`, `\f`, `\n`, `\r` and `\t`. Every other character is written
  `\u` followed by four **lowercase** hexadecimal digits: the other control characters
  (`\u0000` to `\u001f`), DEL (`\u007f`) and every character outside ASCII (`\u00e9` for e
  with an acute accent). A character outside the Basic Multilingual Plane is written as its
  UTF-16 surrogate pair (`\ud83d\ude9a` for U+1F69A). `/` is not escaped.
- **Numbers:** integers in decimal, without exponent or leading zeros. A report holds no
  floating-point number. Frozen inputs can (a proposal's confidence); they are written as Python
  writes a float (the shortest form that reads back), so recomputing `frozen_inputs_sha256` outside
  the core needs that rule; the report's own hash does not.
- **Literals:** `true`, `false`, `null`.

The result is pure ASCII, so its UTF-8 bytes are its ASCII bytes. `GET /v1/reports/{id}` returns
the report as JSON a client may re-encode; a third party recomputes `report_sha256` from the
parsed value with the rules above, not from the bytes received.

**A delegated reader cannot recompute the hash.** A token delegated to an assistant reads reports
with the officer who signed withheld (`header.officer: null`), so the JSON it receives is not the
JSON that was signed. It can ask the core to verify the report (`POST /v1/reports/{id}/verify`),
or a reader with the officer's subject can recompute it.

## The signature

The report's hash is signed with the **platform key**: the RS256 key the core signs plugin tokens
with, `PORTORIUM_SIGNING_KEY_PEM`, under the same key id (the RFC 7638 thumbprint of its public
key). The signature is a compact JWS (RFC 7515):

- protected header: `{"alg": "RS256", "kid": "<key id>", "typ": "vnd.portorium.report+jws"}`;
- payload, base64url-encoded: the canonical JSON of
  `{"iss": "<the core's PORTORIUM_PUBLIC_URL>", "report_id": "<report id>", "report_sha256": "<hex>"}`.

The row stores the JWS (`signature`) and the key id (`key_id`); `GET /v1/reports/{id}` returns
both in `signature`, with the algorithm, the hash and the `status` the core found when reading it
(`valid`, or `key_unavailable` for a lost key). To check a report without the core:

1. fetch `GET /.well-known/report-keys.json` (no token needed) and take the key whose `kid` the
   JWS header names;
2. verify the RS256 signature over `<header>.<payload>` with any JOSE library, and check that
   `typ` is `vnd.portorium.report+jws`;
3. decode the payload: it has exactly `iss`, `report_id` and `report_sha256`. Check `report_id`
   against the report's id and `report_sha256` against the SHA-256 of the report's canonical JSON,
   and `iss` against the deployment you expect. The core itself does not compare `iss` with its
   current URL, so a deployment that moves keeps verifying its earlier reports.

The `typ` and the payload's exact shape keep a report signature apart from the platform's tokens,
which are JWTs signed with the same key.

## Trusted keys

Which keys are trusted is **configuration, never a table**: someone who owns the tables can rewrite
a report and sign it with a key of their own, so a key counts only when the deployment says so.

| Setting | Holds |
|---|---|
| `PORTORIUM_SIGNING_KEY_PEM` | The current key, which signs new reports (and platform tokens) |
| `PORTORIUM_REPORT_RETIRED_KEYS` | The retired keys: a JWKS document, inline JSON (starting with `{`) or the path of a file holding it. Each key is an RSA public JWK (`kty`, `n`, `e`, `kid`, optional `alg` `RS256` and `use` `sig`) with its `retired_at`, a time with its zone. Its `kid` must be its RFC 7638 thumbprint, recomputed at startup; it must have at least 2048 bits, be listed once and not be the current key |
| `PORTORIUM_REPORT_LOST_KEY_IDS` | Comma-separated ids of keys whose public key is gone. None may be published |

A key set that cannot be trusted stops the service at startup, naming the setting. The current
and retired keys are published at `GET /.well-known/report-keys.json`, each with `retired_at`
(`null` for the current one). Retired keys are **never** added to the token JWKS
(`/.well-known/jwks.json`): JOSE libraries ignore a retirement mark, so plugins would keep
accepting tokens signed with a retired key.

A signature whose key id is the current or a retired key is checked with it. A key id the
deployment declared lost answers `key_unavailable`. **Any other key id is a mismatch**
(`report.signature`, `unknown_key`), and the report is not shown.

## Rotating the key

Replacing `PORTORIUM_SIGNING_KEY_PEM` without these steps makes every report signed before a
`mismatch` (`unknown_key`).

1. **Keep the old public key.** Read `GET /.well-known/report-keys.json` and copy the entry whose
   `retired_at` is `null`: it is the key about to be retired.
2. **Date it.** Set its `retired_at` to the time of the rotation, with its zone, for example
   `"2026-12-08T12:00:00+00:00"`.
3. **Add it to the retired set.** Append it to the `keys` of the document in
   `PORTORIUM_REPORT_RETIRED_KEYS` (inline, or the file it names), keeping every key retired
   before. Store that document where database administrators cannot write: it is a trust anchor.
4. **Rotate.** Set the new private key in `PORTORIUM_SIGNING_KEY_PEM` and restart every instance.
   Platform tokens signed with the old key stop verifying at once, as they always did.
5. **Check.** `GET /.well-known/report-keys.json` lists the new key with `retired_at: null` and
   the old one retired, and `POST /v1/reports/{id}/verify` on a report signed before answers
   `reproduced`.

Never remove a retired key while reports it signed must verify. If an old public key is lost,
list its id in `PORTORIUM_REPORT_LOST_KEY_IDS`: its reports then answer `key_unavailable`, and so
does a forgery that names it (below). If a private key leaked, rotate at once; the core cannot
tell a report it signed after the leak from an earlier one, because `signed_at` is the server's
clock, not a trusted timestamp.

## What a signature proves

It proves that a holder of a trusted key signed that report hash for that report id, and so the
report, its chain's head, the hash of all its frozen inputs and the documents it is worded with.
Someone who owns the tables but holds no trusted private key cannot make a changed report, frozen
input, audit entry, event or document verify as `reproduced`: the most they can obtain is
`key_unavailable`, by naming a key the deployment declared lost.

It does not prove that what the officer recorded is true, nor who wrote each draft event before
signing ([inspections.md](inspections.md#storage-and-integrity)), and it carries no trusted time.
Anyone holding a trusted private key can sign a report of their own: keep
`PORTORIUM_SIGNING_KEY_PEM` out of the database's reach.

## Verification

`POST /v1/reports/{id}/verify` (`outcomes:read`, within the caller's office) builds the report
again from its frozen inputs with the builder version they name, and checks every item below,
reporting every difference in the shape of decision verification:

```json
{"status": "mismatch",
 "differences": [{"field": "report.result", "stored": "irregularity", "recomputed": "compliant"}]}
```

| Difference | What it says |
|---|---|
| `report.inputs` | The frozen inputs, or a document they name, cannot be read |
| `report.report_builder_version` | They name a builder this release does not have |
| `report.frozen_inputs_sha256` | The frozen inputs are not those whose hash the row records |
| `report.report_sha256` | The report they give is not the one whose hash the row records |
| `report.<column>` | A column that repeats the frozen inputs (`inspection_id`, `revision`, `supersedes`, `declaration_id`, `declaration_version`, `decision_id`, `controlling_decision_id`, `office`, `result`, `intelligence_category`, `signed_by`, `signed_at`, `last_sequence`, `last_hash`, `report_builder_version`) does not say what they say |
| `report.supersedes` | The revision superseded is not the report, or not the hash, the frozen inputs name |
| `report.signature` | `invalid`: the JWS is not a trusted key's signature of this report's id and hash; `unknown_key`: it names a key the deployment does not trust |
| `report.key_id` | The row's key id is not the one the JWS names |
| `report.audit_entry` | The `inspection.signed` entry is `missing`, or `altered`: its hash does not match its content, or it is not linked to the entries around it |
| `report.audit.<key>` | The entry records another `report_id`, `revision`, `report_sha256`, `frozen_inputs_sha256`, `last_sequence`, `last_hash`, `event_sha256` or `key_id` than the row |
| `report.chain` | The inspection's events do not verify, do not end at the report's head, or do not end with this report's `signed` event (`stored` is where it breaks) |
| `report.inspection` | The inspection is missing, or not signed at the report's head |
| `report.taxonomy`, `report.settings` | The stored document of that version is not the one whose hash the report froze |

The answer is `reproduced` when nothing differs; `mismatch` with the differences otherwise; and
`key_unavailable` when nothing differs but the report names a key declared lost. These names are
stable. The audit entry is checked for its own hash and its links to the entries before and after
it (or the head, read first, so an append in between is not taken for a break); the whole audit
chain is checked by `GET /v1/audit/verify`. A delegated token learns which fields differ, with
their values withheld.

**Reading checks too.** `GET /v1/reports/{id}`, and revising a report, build it again and refuse
(`409 report_unreadable`, logged for an operator) a report whose frozen inputs no longer give its
hash, whose taxonomy or settings document changed, or whose signature is not a trusted key's.
Lists are read from the row's columns, which verification checks.
