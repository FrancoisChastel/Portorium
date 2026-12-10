import { useCallback } from 'react';
import { localeOf, type Lang } from '../../i18n/catalogue';
import { useI18n } from '../../i18n/I18nProvider';

/** Two decimals, as a declaration form shows amounts. The decimal string is formatted exactly. */
export function formatAmount(lang: Lang, value: string): string {
  const format = new Intl.NumberFormat(localeOf(lang), { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return format.format(value as Intl.StringNumericLiteral);
}

/** Weights and quantities, with no more decimals than they have. */
export function formatMeasure(lang: Lang, value: string): string {
  const format = new Intl.NumberFormat(localeOf(lang), { maximumFractionDigits: 4 });
  return format.format(value as Intl.StringNumericLiteral);
}

export function useAmount(): (value: string, currency?: string) => string {
  const { lang } = useI18n();
  return useCallback(
    (value: string, currency?: string) => (currency ? `${formatAmount(lang, value)} ${currency}` : formatAmount(lang, value)),
    [lang],
  );
}

/** A calendar day (`YYYY-MM-DD`), the same wherever the reader is. */
export function formatDay(lang: Lang, day: string): string {
  return new Intl.DateTimeFormat(localeOf(lang), { dateStyle: 'medium', timeZone: 'UTC' }).format(new Date(`${day}T00:00:00Z`));
}
