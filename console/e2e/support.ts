import { expect, type APIRequestContext, type Page } from '@playwright/test';

/** The API that `make dev` starts. */
export const API = process.env.PORTORIUM_API_URL ?? 'http://127.0.0.1:18080';
export const WIDTHS = [320, 768, 1024, 1440] as const;
export const LANGS = ['en', 'fr'] as const;
export type Lang = (typeof LANGS)[number];

export type Person = 'A. Novak' | 'B. Silva' | 'M. Okafor' | 'C. Mensah' | 'E. Dubois';

const OFFICERS: readonly Person[] = ['M. Okafor'];

/** Where a person lands after sign-in: an officer's home greets them, the others see the findings list. */
function landing(person: Person, lang: Lang): RegExp | string {
  if (OFFICERS.includes(person)) {
    return new RegExp(person.replace('.', '\\.'));
  }
  return lang === 'fr' ? 'Liste des constatations' : 'Findings list';
}

/** Sign in through the development sign-in page, in `lang`. */
export async function signIn(page: Page, person: Person, lang: Lang = 'en'): Promise<void> {
  await page.goto('sign-in');
  if (lang === 'fr') {
    await page.getByRole('button', { name: 'Français' }).click();
  }
  await page.getByRole('radio', { name: new RegExp(person.replace('.', '\\.')) }).check();
  await page.getByRole('button', { name: new RegExp(person.replace('.', '\\.')) }).click();
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(landing(person, lang));
}

async function bearer(
  request: APIRequestContext,
  subject: string,
  roles: readonly string[] = ['risk_admin'],
): Promise<Record<string, string>> {
  const response = await request.post(`${API}/v1/dev/sign-in`, { data: { subject, roles } });
  expect(response.ok()).toBe(true);
  const body = (await response.json()) as { data: { token: string } };
  return { Authorization: `Bearer ${body.data.token}` };
}

interface Summary {
  readonly version: number;
  readonly status: string;
  readonly created_by: string;
}

async function data<T>(request: APIRequestContext, path: string, headers: Record<string, string>): Promise<T> {
  const response = await request.get(`${API}${path}`, { headers });
  expect(response.ok(), path).toBe(true);
  return ((await response.json()) as { data: T }).data;
}

function canonical(value: unknown): string {
  return JSON.stringify(value, (_key, item: unknown) =>
    item && typeof item === 'object' && !Array.isArray(item)
      ? Object.fromEntries(Object.entries(item).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)))
      : item,
  );
}

/**
 * The version of a draft by A. Novak waiting for review. `make dev` seeds one (version 2); once
 * it is approved, a new one is written that differs from the version in force by switching
 * between the two seeded documents, so the journey can be replayed without a reset.
 */
export async function ensureDraft(request: APIRequestContext): Promise<number> {
  const headers = await bearer(request, 'admin-a');
  const versions = await data<Summary[]>(request, '/v1/taxonomies', headers);
  const waiting = versions.find((item) => item.status === 'draft' && item.created_by === 'admin-a');
  if (waiting) {
    return waiting.version;
  }
  type Version = { document: unknown };
  const active = await data<Version>(request, '/v1/taxonomies/active', headers);
  const first = await data<Version>(request, '/v1/taxonomies/1', headers);
  const second = await data<Version>(request, '/v1/taxonomies/2', headers);
  const next = canonical(active.document) === canonical(second.document) ? first : second;
  const created = await request.post(`${API}/v1/taxonomies`, { headers, data: next.document });
  expect(created.status()).toBe(201);
  return ((await created.json()) as { data: { version: number } }).data.version;
}

/** A findings list the API refuses, for the upload's problem list. */
export const INVALID_TAXONOMY = JSON.stringify({
  languages: ['en', 'fr'],
  categories: [{ code: 'VAL', label: { en: 'Valuation' }, description: { en: 'Value.', fr: 'Valeur.' } }],
  types: [
    {
      code: 'VAL.001',
      category: 'VAL',
      label: { en: 'Undervaluation', fr: 'Sous-évaluation' },
      description: { en: 'Too low.', fr: 'Trop basse.' },
      infraction: true,
      severity: 'high',
      conflicts: ['VAL.009'],
      summary: { en: 'Value {found} found', fr: 'Valeur {found} constatée' },
    },
  ],
});

/**
 * A new declaration of leather footwear, which the seeded footwear rule sends to a documentary
 * check, decided by the connector: it waits for an inspection at OFF-01. Journeys that open
 * inspections use their own, so they can be replayed without a reset.
 */
export async function decideWaiting(request: APIRequestContext): Promise<string> {
  const headers = await bearer(request, 'connector-1', ['integrator']);
  const id = `E2E-${Date.now().toString(36).toUpperCase()}-${Math.floor(Math.random() * 1000)}`;
  const declaration = {
    declaration_id: id,
    version: 1,
    office: 'OFF-01',
    flow: 'import',
    regime_code: 'IM4',
    registered_at: new Date().toISOString(),
    importer: { id: 'IMP-0042', name: 'Harbour Trading Ltd', registered_on: '2014-05-12' },
    declarant: { id: 'DCL-0007', name: 'Quayside Customs Brokers' },
    currency: 'USD',
    line_items: [
      {
        line_no: 1,
        hs_code: '64039900',
        description: 'Leather footwear',
        customs_value: '12000',
        gross_weight_kg: '480',
        origin_country: 'VN',
        quantity: '960',
        unit: 'pair',
      },
    ],
  };
  const response = await request.post(`${API}/v1/decisions`, { headers, data: declaration });
  expect(response.status(), await response.text()).toBe(201);
  return id;
}

/** The inspection an officer has open on a declaration, as the API reads it. */
export async function inspectionOf(request: APIRequestContext, declarationId: string): Promise<string> {
  const headers = await bearer(request, 'officer-m', ['verifier']);
  const read = await data<{ inspection: { inspection_id: string | null } }>(request, `/v1/declarations/${declarationId}`, headers);
  expect(read.inspection.inspection_id).not.toBeNull();
  return read.inspection.inspection_id ?? '';
}
