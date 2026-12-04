# Value outlier — example signal provider

A complete Portorium plugin in one file ([`app.py`](app.py)). It emits one signal,
`low_value_per_kg`: the score rises from 0 to 1 as a declaration's customs value per kilogram
falls from a reference value to zero.

**The heuristic is a toy.** It compares every declaration with one fixed number, whatever the
goods. It exists to show the plugin contract, not to detect undervaluation. Do not run it against
real declarations and act on the result.

## What it shows

| Part of the contract | Where |
|---|---|
| The manifest the core needs | [`manifest.json`](manifest.json) |
| `POST /v1/signals`: request in, scores out | `signals()` |
| Verifying the core's token on every request: signature against the core's JWKS, `iss`, `aud`, `exp` | `core_token_check()` |
| Refusing a token that a user delegated (valid, but not the core) | `core_token_check()` |
| A health endpoint that needs no token | `health()` |
| A `model_version` that changes with the scoring | `MODEL_VERSION` |

The full contract is in [`docs/plugins.md`](../../../docs/plugins.md).

## Run it

```bash
export PORTORIUM_CORE_URL=http://localhost:8000     # the core's PORTORIUM_PUBLIC_URL
export VALUE_OUTLIER_REFERENCE_PER_KG=5.0           # optional, default 5.0
uvicorn app:create_app --factory --port 8080
```

`PORTORIUM_CORE_URL` must be exactly the core's public URL: it is the expected issuer of the
tokens, and the plugin fetches the core's public key from
`$PORTORIUM_CORE_URL/.well-known/jwks.json`.

## Register it with the core

As a `risk_admin`, with `base_url` in `manifest.json` changed to where the plugin runs (and that
host listed in the core's `PORTORIUM_PLUGIN_ALLOWED_HOSTS` when the list is set; in production the
`base_url` must also use `https`):

```bash
curl -X POST "$CORE/v1/plugins" -H "Authorization: Bearer $TOKEN" \
     -H "Content-Type: application/json" --data @manifest.json
curl -X POST "$CORE/v1/plugins/value-outlier/enable" -H "Authorization: Bearer $TOKEN" \
     -H "Content-Type: application/json" --data '{"reason": "trying the example"}'
```

The signal only influences decisions once the active policy has a threshold for it:

```json
{ "signal": "value-outlier.low_value_per_kg", "at_least": 0.6, "channel": "orange", "control_type": "documentary" }
```

## Scoring

`score = clamp(1 - value_per_kg / reference, 0, 1)`, where `value_per_kg` is the sum of the lines'
customs values divided by the sum of their gross weights. A declaration with no weight scores 0.

## Tests

The plugin is tested from the core's repository, including an end-to-end decision in which the
core calls it: [`tests/api/test_example_plugin.py`](../../../tests/api/test_example_plugin.py).
`create_app(public_key=...)` lets a test supply the core's public key instead of fetching the JWKS.
