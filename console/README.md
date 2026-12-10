# Portorium console

The web console of Portorium: React 19, TypeScript in strict mode and Vite. It lives in this
repository and is served by the API under `/console/`, from the same origin and under a strict
content security policy ([ADR 0010](../docs/adr/0010-console-in-the-core-repository.md)). The
console holds no authority: it shows what a person's roles allow, and the API checks every request.

Phases C0 and C1 of the [0.2 plan](../docs/plans/0.2-learning-loop.md) give the foundation, the
findings-list screens and the declaration at the centre:

- **Development sign-in**: pick one of five fictional people and a language. Without it, the page
  says that sign-in with the organisation's identity provider is not available yet: OIDC with PKCE
  comes in a later phase of the plan.
- **Findings list**: the version in force, by category, with an accent-insensitive search and the
  full detail of each finding type: fields, report wording, the corrections that propose it,
  conflicts and its reference.
- **Versions**, for anyone who can read the findings list: every version with its status; a new
  version uploaded as JSON (administrators); a draft's review, showing what changed since the
  version in force before the decision, approval and rejection, and withdrawal by its author.
- **The officer's home** (`/`, for officers; the others start at the findings list): the
  declarations waiting for an inspection, oldest first, each by what to do and its channel,
  without any reason or count of reasons (ADR 0013); **Start next**, the one main action, which
  opens the oldest; finding a declaration; and the officer's own inspections in progress.
- **The declaration** (`/declarations/<number>`): what to do first, in the deployment's words, with
  the one action an officer has there (inspect it, which asks why since it is not "start next";
  continue or resume their own inspection); the declaration laid out like the form, with the
  totals worked out; "what to check", each point numbered and said in plain words, the same
  number marking the part of the declaration it is about; a standing control and services that
  did not answer; where the inspection stands; the versions. Analysts and auditors also see how
  each version was decided, the random draw included; officers never do, since the API gives them
  no such view.
- **Search** (⌘K or Ctrl+K from any screen, or the button in the bar): declarations by the start
  of their number, from the keyboard, with a quick look at the one chosen. For an officer, the
  quick look names no trader; the declaration's page does.
- `/inspections/<id>` says that recording findings comes with phase C2, which replaces it.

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

Set `PORTORIUM_DEV_API_PORT` or `PORTORIUM_DEV_CONSOLE_PORT` to run on other ports.

### What the seed holds

`scripts/seed_dev.py` puts the example findings list (`examples/taxonomy/findings-v1.json`) in
force as version 1, written by A. Novak (`admin-a`) and approved by B. Silva (`admin-b`), and
leaves a draft version 2 by A. Novak with three small changes: a French label reworded, a search
word added and an optional field added. Sign in as B. Silva to review and approve it; as A. Novak,
the console explains why the author cannot.

For the screens to come, it then works through the API, in its own process, as the people below
(`scripts/seed_api.py`): every write is a request with a development token, so separation of
duties, validation and the audit log apply and everything it writes verifies.

| Who | Subject | Role | In the seed |
|---|---|---|---|
| A. Novak | `admin-a` | Risk administrator | Writes the findings list, the settings and the policy; registers the signal provider |
| B. Silva | `admin-b` | Risk administrator | Approves them |
| C. Mensah | `author-c` | Rule author | Writes the rules |
| D. Haddad | `approver-d` | Rule approver | Approves two of them; the third waits for review |
| M. Okafor | `officer-m` | Officer | Inspects; has one inspection open and one waiting for the importer |
| N. Petrov | `officer-n` | Officer | Inspects; has one inspection paused, to take over |
| E. Dubois | `auditor-e` | Auditor | Reads everything, verifies |
| (connector) | `connector-1` | Integrator | Sends the declarations; not offered at sign-in |

Each holds one role, so none holds roles that may not be held together (ADR 0014).

- **In force:** the example settings (`examples/settings/settings-v1.json`); a policy with two
  thresholds on a signal and a 2% random draw at the documentary check; the rules "Footwear,
  chapter 64" (orange, documentary) and "Passenger cars imported by a new importer" (red,
  physical); "Garments from several origins", submitted and waiting for D. Haddad.
- **A stand-in signal provider**, `dev-valuation` (`scripts/seed_signals.py`), which the seed
  answers in its own process: a toy score of value per kilogram that proposes an under-valuation
  when it is high. It is disabled once the seed is done, since nothing answers it afterwards; the
  decisions keep its signals and proposals.
- **A footwear census:** 31 declarations (`DEV-2026-000100` to `-000130`) the footwear rule sent
  to a documentary check, inspected by both officers with "start next" and signed: 12 irregular,
  18 compliant, one not performed. That is enough for the rule's precision to be shown
  (`GET /v1/rules/{id}/versions/1/performance`); its base rate and lift say there is no random
  reference yet.
- **Inspections in every state:** `DEV-2026-000201`, under-valued footwear with its invoice,
  packing list and bill of lading, which the rule and the signal both sent to a physical
  examination: open, with a corrected quantity confirmed as a finding, an origin-marking finding,
  the signal provider's proposal still undecided and one reason still unanswered. `-000202`, a
  car of a new importer, paused by N. Petrov. `-000203`, footwear waiting for the importer's
  answer to a valuation query.
- **Waiting to be started:** `DEV-2026-000301`, a car amended to an established importer after
  the rule sent it to a physical examination, which a standing still holds there (ADR 0015);
  `-000302`, footwear with its documents; `-000303`, mobile phones the signal sent to the scanner.
- **Green:** `DEV-2026-000401` to `-000404`, which nothing sends to control. The random draw may
  still select one, at 2%: the sampling seed is generated for each `.dev/`, so which declarations
  are drawn differs from one machine to another. Everything else is the same everywhere.

Each part is seeded once: the findings list when there is none, the rest when no policy exists.

`make dev` rebuilds `console/dist` first when a source is newer, so the build the API serves is
never stale. The settings, secrets and signing key go to the API's processes only, never to the
console's development server.

`make dev-reset` deletes `.dev/`, so the next `make dev` starts again from the seeded state. To
add another findings-list draft to review without a reset:

```bash
(set -a; source .dev/env; set +a; PORTORIUM_DEV_SIGN_IN=true uv run python scripts/seed_dev.py --another-draft)
```

The development sign-in route, `POST /v1/dev/sign-in`, hands out a token for any role without a
password, but refuses roles that may not be held together, as every other route would
(`403 role_conflict`, ADR 0014): the officer's role with any other. It exists only when `PORTORIUM_DEV_SIGN_IN=true` is set in development with
`PORTORIUM_AUTH_MODE=dev`; only `make dev` and the end-to-end tests set it, the API logs a warning
when it is on, and production refuses it. The console asks `GET /v1/console/config` whether it is
offered.

## Develop

Run these in `console/`:

| Command | What it does |
|---|---|
| `npm run dev` | The development server alone (start the API first, as `make dev` does) |
| `npm run lint` | ESLint: typescript-eslint, the rules of hooks, jsx-a11y |
| `npm run typecheck` | TypeScript, application and tooling |
| `npm test` | Vitest and Testing Library |
| `npm run build` | Type-check and build into `dist/` |
| `npm run budget` | Fail if a JavaScript chunk is over 300 kB gzipped, and print the sizes |
| `npm run e2e` | Playwright, against `make dev` |
| `npm run e2e:ci` | Journeys, axe and CSP against the API-served build, on a throwaway database (CI runs it) |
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
├── lib/              pure helpers: taxonomy, search, version diff, the declaration snapshot and its
│                     totals, reasons in plain words, channel tones, the settings' words
├── components/ui/    shared pieces: icons, states, facts strip, page heading, channel mark,
│                     inspection status, dialog
├── features/
│   ├── sign-in/      development sign-in
│   ├── shell/        app bar, navigation by role, focus after navigation
│   ├── home/         the officer's home: waiting list, start next, their inspections
│   ├── declarations/ the declaration page, opening with a reason, its queries
│   ├── search/       the search palette and the quick look
│   ├── inspections/  where an inspection opens, until phase C2
│   ├── labels/       the deployment's words for channels and controls, and services' names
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
  `localStorage`. Signing in or out empties the query cache, and every query key names the person,
  so the next person in the same tab never sees the previous one's data.
- **Data from the API is checked before it is shown.** A taxonomy document that does not have the
  expected shape is reported, not rendered; a field type, correction path or severity the console
  does not know yet is shown as it is. A page that fails while rendering shows a translated error
  inside the shell.
- **Accessibility**: WCAG 2.2 AA. Semantic HTML, labels, full keyboard use, visible focus, focus
  moved to the page heading after each navigation, `aria-live` for results, and reduced motion.
- State that should survive a reload or be shared, such as the category, the search and the chosen
  type, lives in the URL.
- **Channel colours come from the channel's rank** in the policy its decision was decided under
  (`channel_rank` in the API), from calm (the default channel) to the alert (the strictest),
  never from its code, and always beside the channel's name.
- **Officers' screens never show** how a decision was reached, the random draw, or any reason or
  count of reasons in a list. The console shows what the API gives each role; tests check the
  officer's screens for it, as the API's own tests check its responses.
- Each screen is its own chunk, loaded on first visit.

## End-to-end tests

`npm run e2e` runs Playwright against `make dev`, and `npm run e2e:ci` runs every spec below but
the screenshots against the build served by the API, which Playwright starts itself on a
throwaway database (`scripts/e2e-server.sh`; run `npm run build` first). CI runs the latter.

- `review.spec.ts`: A. Novak is not offered approval of her own draft; B. Silva reviews what
  changed, approves, and the findings list shows the new version. When no draft waits, the test
  writes one through the API that differs from the version in force, so it can be replayed.
- `declarations.spec.ts`: an officer starts the next declaration waiting; an officer opens a
  declaration directly with a reason, from the keyboard; the dialog closes with Escape and gives
  the focus back; an auditor sees how a decision was made and an officer never does; the search
  finds, peeks and opens, from the keyboard. Journeys that open an inspection first have the
  connector decide a declaration of their own, so they can be replayed.
- `a11y.spec.ts`: axe (WCAG 2.2 AA rules) on the main pages in English and French (the
  officer's home, the declaration for an officer and an auditor, the opening dialog, the search
  with its quick look, and the findings-list screens), and keyboard focus.
- `screenshots.spec.ts`: each screen at 320, 768, 1024 and 1440 pixels, in English and French, and the
  review of a draft captured whole, saved in `e2e/screenshots/` (ignored by git).
- `reflow.spec.ts`: at 320 pixels, in English and French, no screen and no dialog scrolls sideways
  (WCAG 1.4.10); a data table may scroll inside its own frame.
- `csp.spec.ts`: the built console, served by the API, works under its content security policy.
  Locally it skips when no build is served; in CI it fails instead.

The browser is Chromium for Playwright 1.63 (`npx playwright install chromium`).

## Serve the build

```bash
npm run build
PORTORIUM_CONSOLE_DIR=console/dist uv run portorium serve
```

The API serves the files under `/console/`, answers unknown pages with `index.html`, and adds the
content security policy, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` and a
`Permissions-Policy` that turns off the camera, the microphone and geolocation. The Docker image
builds the console in a Node stage and sets `PORTORIUM_CONSOLE_DIR` itself.
