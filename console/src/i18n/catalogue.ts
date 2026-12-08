import en from './en.json';
import fr from './fr.json';

/**
 * The console's own message catalogue. Every word the console shows comes from here
 * (ADR 0011); taxonomy content comes from the taxonomy document in its own languages.
 */
export const LANGUAGES = ['en', 'fr'] as const;
export type Lang = (typeof LANGUAGES)[number];
export const DEFAULT_LANGUAGE: Lang = 'en';

export type MessageKey = keyof typeof en;
type Catalogue = Readonly<Record<MessageKey, string>>;

/** Typed so that a key missing from either language fails the type check. */
export const catalogues: Readonly<Record<Lang, Catalogue>> = { en, fr };

export type Vars = Readonly<Record<string, string | number>>;

/** Keys that come in `.one` and `.other` forms, chosen by the count. */
export type PluralKey = { [K in MessageKey]: K extends `${infer Base}.one` ? Base : never }[MessageKey];

const LOCALES: Readonly<Record<Lang, string>> = { en: 'en-GB', fr: 'fr-FR' };

export function localeOf(lang: Lang): string {
  return LOCALES[lang];
}

/** Whether `key` names a message, for codes from data that the console may not know yet. */
export function isMessageKey(key: string): key is MessageKey {
  return Object.hasOwn(catalogues.en, key);
}

export function isLang(value: unknown): value is Lang {
  return typeof value === 'string' && (LANGUAGES as readonly string[]).includes(value);
}

export function translate(lang: Lang, key: MessageKey, vars?: Vars): string {
  const template = catalogues[lang][key];
  if (!vars) {
    return template;
  }
  return template.replace(/\{(\w+)\}/g, (match, name: string) =>
    name in vars ? String(vars[name]) : match,
  );
}

export function translatePlural(lang: Lang, base: PluralKey, count: number, vars?: Vars): string {
  const form = new Intl.PluralRules(localeOf(lang)).select(count) === 'one' ? 'one' : 'other';
  const key = `${base}.${form}` as MessageKey;
  return translate(lang, key, { count: formatNumber(lang, count), ...vars });
}

export function formatNumber(lang: Lang, value: number): string {
  return new Intl.NumberFormat(localeOf(lang)).format(value);
}

export function formatDate(lang: Lang, iso: string): string {
  return new Intl.DateTimeFormat(localeOf(lang), { dateStyle: 'medium' }).format(new Date(iso));
}

export function formatDateTime(lang: Lang, iso: string): string {
  return new Intl.DateTimeFormat(localeOf(lang), { dateStyle: 'medium', timeStyle: 'short' }).format(
    new Date(iso),
  );
}
