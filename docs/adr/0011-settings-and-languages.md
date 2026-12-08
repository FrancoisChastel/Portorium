# 0011. Display settings, control-type configuration and languages as audited data

- Status: accepted
- Date: 2026-12-08

## Context

The console must speak to officers in their language, starting with English and French. It must
say "Scan the goods" rather than `scanner`, and show the inspection steps that fit each kind of
control. The core holds no national wording (design rule 7), and the policy defines channels and
control types only as codes.

Some administrations will connect their cargo scanners. Others will enter scan results by hand,
and that has to work without any integration.

## Decision

- **Deployment settings are data in the core**, separate from the decision policy, because they
  do not change any decision. They are read by everyone, changed by `risk_admin` (one person),
  versioned, and every change is audited. They hold:
  - the languages enabled and the default;
  - for each channel and control type of the policy, a label and an instruction per language;
  - for each control type, the sections the inspection shows (documents, scanner result, physical
    examination with its scopes);
  - whether a scanner integration is switched on (off by default).
- **Everything a person reads is translatable.**
  - The console's text is in message catalogues.
  - The taxonomy's labels and summary templates exist per language.
  - Reports are generated in the officer's language, and their data form uses codes, not words.
  - English and French are complete from the start.
- **Scanner integration follows the WCO Unified File Format (UFF).** A device connector posts a
  scan result to an open inspection, referring to the UFF dataset, as a proposed finding with
  evidence. The officer confirms or rejects it like any automatic finding. Without a connector,
  the officer enters the result by hand.

## Consequences

- An administration changes wording, adds a language or tunes the inspection steps without a code
  change and without a policy approval.
- A policy change that adds a channel or control type leaves it without a label until the settings
  are updated. The console then shows the code, and the settings screen points out the gap.
- Scanners from different vendors can be connected through one vendor-neutral format, and nothing
  depends on them being connected.

## Alternatives considered

- **Labels in the policy document.** Versioned with the policy, but every wording fix would need a
  second approver and a new policy version, for something that never changes a decision.
- **A configuration file per deployment.** Simple, but not audited, not editable from the console,
  and easy to let drift between environments.
- **Vendor-specific scanner adapters in the core.** Faster for one vendor, but each vendor would
  need its own code and its own maintenance.
