import type { MessageKey, Vars } from '../../i18n/catalogue';

/**
 * Codes from the taxonomy in words. A code the console does not know yet (a new field type,
 * a new severity) is shown as it is rather than breaking the page.
 */
export type Translate = (key: MessageKey, vars?: Vars) => string;

const FIELD_KINDS: Readonly<Record<string, MessageKey | undefined>> = {
  string: 'fieldType.string',
  text: 'fieldType.text',
  number: 'fieldType.number',
  amount: 'fieldType.amount',
  enum: 'fieldType.enum',
  date: 'fieldType.date',
  line: 'fieldType.line',
};

const SEVERITIES: Readonly<Record<string, MessageKey | undefined>> = {
  high: 'severity.high',
  medium: 'severity.medium',
  low: 'severity.low',
  none: 'severity.none',
};

export function fieldKindText(t: Translate, kind: string): string {
  const key = FIELD_KINDS[kind];
  return key ? t(key) : kind;
}

export function severityText(t: Translate, severity: string): string {
  const key = SEVERITIES[severity];
  return key ? t(key) : severity;
}

/** The tone of a severity's marker; an unknown severity gets the neutral one. */
export function severityTone(severity: string): 'high' | 'medium' | 'low' | 'none' {
  return severity === 'high' || severity === 'medium' || severity === 'low' ? severity : 'none';
}
