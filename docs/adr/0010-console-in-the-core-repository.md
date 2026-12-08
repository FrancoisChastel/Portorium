# 0010. A web console in the core repository, served by the API

- Status: accepted
- Date: 2026-12-08

## Context

Officers, analysts and administrators need to record outcomes, read performance and replay draft
rules without writing API calls. The roadmap placed a web console in 0.3. Version 0.2 brings it
forward for the screens its own features need. Its placement and how it is delivered have lasting
consequences for deployment and security.

## Decision

- The console lives in `console/` in this repository. It is part of the core, not a plugin.
- React with TypeScript in strict mode, built with Vite: the stack of the prototype the project grew
  out of.
- The build output is served by the API under `/console/`, from the same image and the same origin.
  The content security policy allows scripts from the same origin only, with no inline scripts.
- The API client is generated from the API's OpenAPI schema and type-checked in CI.
- The console holds no authority. It shows what the user's permissions allow, and the API enforces
  every check.
- Visual rules that follow from the core's design rules: channel colours come from their rank in
  the active policy, not from their names; every rate is shown with its interval and n; user-facing
  text lives in a message catalogue; fonts are self-hosted.

## Consequences

- One image to deploy and no cross-origin configuration.
- A backend change that breaks the console fails CI before it merges.
- The repository gains a Node toolchain, used only to build the console. The Python package does not
  depend on it at runtime.
- Administrations that want their own front end can still use the API, which stays the contract.

## Alternatives considered

- **A separate repository.** Cleaner separation, but the console would drift from the API it
  depends on, and every API change would need two coordinated releases.
- **A separate container behind a reverse proxy.** Familiar, but it adds cross-origin or routing
  configuration to every deployment for no gain at this size.
- **Server-rendered pages from the API.** No Node toolchain, but a poor fit for the interactive
  screens (findings forms, sandbox, charts) and for a design system.
