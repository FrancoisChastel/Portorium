import { expect, type APIRequestContext, type Page } from '@playwright/test';

/** The API that `make dev` starts. */
export const API = process.env.PORTORIUM_API_URL ?? 'http://127.0.0.1:18080';
export const WIDTHS = [1024, 1440] as const;
export const LANGS = ['en', 'fr'] as const;
export type Lang = (typeof LANGS)[number];

const NAMES = { 'A. Novak': 'admin-a', 'B. Silva': 'admin-b', 'M. Okafor': 'officer-m' } as const;
export type Person = keyof typeof NAMES;

/** Sign in through the development sign-in page, in `lang`. */
export async function signIn(page: Page, person: Person, lang: Lang = 'en'): Promise<void> {
  await page.goto('sign-in');
  if (lang === 'fr') {
    await page.getByRole('button', { name: 'Français' }).click();
  }
  await page.getByRole('radio', { name: new RegExp(person.replace('.', '\\.')) }).check();
  await page.getByRole('button', { name: new RegExp(person.replace('.', '\\.')) }).click();
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(lang === 'fr' ? 'Liste des constatations' : 'Findings list');
}

async function bearer(request: APIRequestContext, subject: string): Promise<Record<string, string>> {
  const response = await request.post(`${API}/v1/dev/sign-in`, { data: { subject, roles: ['risk_admin'] } });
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
