# 0002. AGPL core and out-of-process plugins

- Status: accepted
- Date: 2026-12-04

## Context

The services that surround the core (assistants, documentary control, classification, valuation) are
developed separately, in more than one language, some under AGPL and some under permissive licences.
Administrations will also want to plug in their own models, which they may not be able to publish.

## Decision

The core is licensed AGPL-3.0-or-later. A plugin is always a separate service that the core reaches
over HTTP through a versioned contract. No plugin code is loaded into the core's process, and no
plugin code is copied into this repository.

## Consequences

- Anyone who runs a modified core as a service must make their changes available, which keeps
  improvements to the decision logic in the commons.
- A plugin is a separate work. It may be written in any language and released under any licence,
  including a private one, without affecting the core's licence or being affected by it.
- A failing or slow plugin cannot crash the core; the cost is a network hop and a contract to keep
  stable.
- The contract, not the code, is the integration surface, so it is versioned and documented.

## Alternatives considered

- **Permissive licence (Apache-2.0).** Easier for vendors to adopt, but lets a modified core be
  operated without sharing the changes.
- **In-process plugins (Python entry points).** Faster and simpler to call, but ties every plugin to
  Python and to the core's licence, and lets a plugin fault take the core down.
- **One monorepo holding the plugins.** Mixes licences, languages and release cycles in one place.
