# Example deployment settings

[`settings-v1.json`](settings-v1.json) is a complete set of deployment settings in English and
French for the example policy used throughout the project (channels `green`, `orange`, `red`;
control types `none`, `documentary`, `scanner`, `physical`). The format, its validation and the
lifecycle of a settings version are described in [`docs/settings.md`](../../docs/settings.md).

**It is an example, not a standard.** Portorium ships no settings of its own: each administration
names its channels and control types in its own terms and writes its own checklists. Start from
this file, adapt it, and have it approved like any other settings version.

## What it contains

- **Languages.** English and French are enabled. English is the default, so the console falls back
  to it, and it is the official language in which reports are signed and printed.
- **Labels.** A name and an instruction for each channel and control type, for example `scanner`:
  "Scanner inspection", "Scan the goods" / "Contrôle au scanner", "Scannez les marchandises".
- **What each control type shows, and its standard checklist:**

| Control type | Sections | Checklist |
|---|---|---|
| `none` | none | none |
| `documentary` | documents | 6 items: the invoice against the declared values, quantities and descriptions; freight and insurance in the customs value; the transport document; the tariff classification; the origin documents and any preference; licences, permits and certificates |
| `scanner` | documents, seals, scanner result | 4 items: the seal numbers before scanning; the image against the declared goods; anomalies such as unexpected densities or false walls; goods not in the declaration |
| `physical` | documents, seals, physical examination, samples, declarant presence | 8 items: the seals; the package count; the weight; marks and numbers; the goods against their description, quantity and classification; origin marking; prohibited, restricted or counterfeit goods; new seals |

A physical examination records its scope: full unloading, partial unloading, examination at the
container door, or selected packages opened.

Every checklist item applies to every inspection of its control type, so an officer can tick each
one honestly. Steps taken only sometimes are not checklist items: samples have their own section,
and referring goods for physical examination after an unclear scan is the officer's decision, not a
step of every scan.

Every text exists in both languages. The French uses customs vocabulary: circuit vert, mainlevée,
contrôle documentaire, visite physique, titre de transport, dépotage, scellés.

- **Intelligence categories**, for the intelligence signal an officer can record with an
  inspection: smuggling route, new modus operandi, suspicious trader, document fraud, and other.

Checklist items, scopes and intelligence categories have identifiers such as `package_count`,
`full_unloading` or `smuggling_route`. Reports record those identifiers, not the wording, so a
report can be shown in either language.

## Load it

Settings are written by one `risk_admin` and approved by another. With the evaluation stack
running (`make up`, which uses development sign-in), from this directory:

```bash
export CORE=http://localhost:8000
WRITER=$(docker compose exec -T api portorium dev-token --sub admin-a --roles risk_admin)
APPROVER=$(docker compose exec -T api portorium dev-token --sub admin-b --roles risk_admin)

# Create a draft. The answer carries its version number.
curl -X POST "$CORE/v1/settings" -H "Authorization: Bearer $WRITER" \
     -H "Content-Type: application/json" --data @settings-v1.json

# Approve it as someone else (replace 1 with the version returned above).
curl -X POST "$CORE/v1/settings/1/approve" -H "Authorization: Bearer $APPROVER" \
     -H "Content-Type: application/json" --data '{"comment": "example settings"}'

# The active settings, with the gaps between them and the active policy.
curl "$CORE/v1/settings/active" -H "Authorization: Bearer $APPROVER"
```

With the example policy active (the one `examples/quickstart.py` publishes), the answer's
`warnings` list is empty. In production, the tokens come from the administration's identity
provider instead.

The file is checked in the core's tests: it must validate, be complete in English and French,
cover the example policy exactly and keep its checklists
([`tests/unit/test_example_settings.py`](../../tests/unit/test_example_settings.py)). It is also
loaded and approved through the API
([`tests/api/test_settings.py`](../../tests/api/test_settings.py)).
