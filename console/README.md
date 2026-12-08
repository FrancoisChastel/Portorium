# Portorium console

The web console of Portorium: React 19, TypeScript in strict mode and Vite. It lives in this
repository and is served by the API under `/console/`, from the same origin and under a strict
content security policy ([ADR 0010](../docs/adr/0010-console-in-the-core-repository.md)). The
console holds no authority: it shows what a person's roles allow, and the API checks every request.

This first slice (phase C0 of the [0.2 plan](../docs/plans/0.2-learning-loop.md)) has the
foundation and the findings-list screens:

- **Development sign-in**: pick one of five fictional people and a language.
- **Findings list**: the version in force, by category, with an accent-insensitive search and the
  full detail of each finding type: fields, report wording, the corrections that propose it,
  conflicts and its reference.
- **Versions**: every version with its status; a new version uploaded as JSON; a draft's review,
  with what changed since the version in force, approval and rejection.

## Run it

From the repository root, with [uv](https://docs.astral.sh/uv/), Node 22 or later, `openssl` and
`curl` installed (no Docker):

```bash
make dev
```

It creates `.dev/` (ignored by git) with random secrets, an RSA signing key and an SQLite
database, applies the migrations, seeds the database, and starts:

| What | Where |
|---|---|
| The console, with hot reload | <http://127.0.0.1:5174/console/> |
| The API (and its documentation at `/docs`) | <http://127.0.0.1:18080> |
| The built console, served by the API under its CSP, when `console/dist` exists | <http://127.0.0.1:18080/console/> |

The seed puts the example findings list (`examples/taxonomy/findings-v1.json`) in force as
version 1, written by A. Novak (`admin-a`) and approved by B. Silva (`admin-b`), and leaves a
draft version 2 by A. Novak with three small changes: a French label reworded, a search word
added and an optional field added. Sign in as B. Silva to review and approve it; as A. Novak, the
console explains why the author cannot.

`make dev-reset` deletes `.dev/`, so the next `make dev` starts from scratch. To add another draft
to review without a reset:

```bash
(set -a; source .dev/env; set +a; uv run python scripts/seed_dev.py --another-draft)
```

The development sign-in route, `POST /v1/dev/sign-in`, exists only when the API runs in
development with development sign-in. Production refuses that configuration.

## Develop

Run these in `console/`:

| Command | What it does |
|---|---|
| `npm run dev` | The development server alone (start the API first, as `make dev` does) |
| `npm run typecheck` | TypeScript, application and tooling |
| `npm test` | Vitest and Testing Library |
| `npm run build` | Type-check and build into `dist/` |
| `npm run e2e` | Playwright, against `make dev` |
| `npm run api:generate` | Regenerate `openapi.json`, `src/api/schema.d.ts` and `src/auth/roles.json` from the API |
| `npm run api:check` | Fail if any of those three is stale (CI runs it) |

`openapi.json` is written by `scripts/export_openapi.py`, which builds the FastAPI application in
process without starting a server. The typed client (`openapi-fetch`) and the taxonomy types come
from it, so a backend change that breaks the console fails the type check. `roles.json` is the
API's role table; the console uses it only to decide what to show.

### Layout

```text
src/
├── api/              generated schema, typed client, error envelope → ApiProblem
├── auth/             session (sessionStorage), role table, permission check
├── i18n/             en.json, fr.json, translate and plural, the language provider
├── lib/              pure helpers: taxonomy, accent-insensitive search, version diff
├── components/ui/    shared pieces: icons, states, facts strip, page heading
├── features/
│   ├── sign-in/      development sign-in
│   ├── shell/        app bar, navigation by role, focus after navigation
│   ├── findings/     the findings browser: rail, search, list, type detail
│   ├── versions/     versions list, upload, review, what changed
│   └── taxonomy/     TanStack Query hooks for the taxonomy API
└── styles/           design tokens and base styles
```

### Rules

- **Every word comes from the catalogue.** Add a key to both `en.json` and `fr.json`; a key
  missing from either fails the type check, and the tests check placeholders, plurals and French
  typography. Taxonomy content comes from the taxonomy document, in the chosen language when it
  has it, otherwise in its first language.
- **Design direction A, "Institutional Swiss"**, from the
  [UX concept](../docs/console/ux-concept.html): IBM Plex Sans and Mono (self-hosted with
  `@fontsource`), warm paper, ink rules, one accent, square markers. Tokens are CSS custom
  properties in `src/styles/tokens.css`. No component library and no utility CSS.
- **It must run under the API's content security policy**: no inline script, no `style`
  attribute in markup, no `data:` fonts (`assetsInlineLimit: 0`), no `eval`.
- **The token stays in `sessionStorage`**, never in `localStorage`. The language choice is kept in
  `localStorage`.
- **Accessibility**: WCAG 2.2 AA. Semantic HTML, labels, full keyboard use, visible focus, focus
  moved to the page heading after each navigation, `aria-live` for results, and reduced motion.
- State that should survive a reload or be shared, such as the category, the search and the chosen
  type, lives in the URL.

## End-to-end tests

`npm run e2e` runs Playwright against `make dev`:

- `review.spec.ts`: A. Novak is not offered approval of her own draft; B. Silva reviews what
  changed, approves, and the findings list shows the new version. When no draft waits, the test
  writes one through the API that differs from the version in force, so it can be replayed.
- `a11y.spec.ts`: axe (WCAG 2.2 AA rules) on the main pages in English and French, and keyboard
  focus.
- `screenshots.spec.ts`: each screen at 1024 and 1440 pixels, in English and French, saved in
  `e2e/screenshots/` (ignored by git).
- `csp.spec.ts`: the built console, served by the API, works under its content security policy.
  Run `npm run build` before `make dev` for it to run.

The browser is Chromium for Playwright 1.63 (`npx playwright install chromium`).

## Serve the build

```bash
npm run build
PORTORIUM_CONSOLE_DIR=console/dist uv run portorium serve
```

The API serves the files under `/console/`, answers unknown pages with `index.html`, and adds the
content security policy, `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer`.
