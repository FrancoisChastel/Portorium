import { isMessageKey, type MessageKey } from '../../i18n/catalogue';
import type { CorrectionMapping } from '../../lib/taxonomy';

type Translate = (key: MessageKey, vars?: Readonly<Record<string, string>>) => string;

const WHOLE_LINE: Readonly<Partial<Record<string, MessageKey>>> = {
  'line.added': 'correction.lineAdded',
  'line.removed': 'correction.lineRemoved',
};

/**
 * A correction mapping in plain words, as the end of "Proposed when an officer corrects…":
 * "the customs value of a line, upwards".
 */
export function correctionPhrase(t: Translate, mapping: CorrectionMapping): string {
  const whole = WHOLE_LINE[mapping.field];
  if (whole) {
    return t(whole);
  }
  // A path or direction this console does not know yet is shown as it is.
  const pathKey = `correction.path.${mapping.field}`;
  const path = isMessageKey(pathKey) ? t(pathKey) : mapping.field;
  const directionKey = `correction.direction.${mapping.direction}`;
  return isMessageKey(directionKey) ? t(directionKey, { path }) : `${path} (${mapping.direction})`;
}

/** What a pre-filled field takes from the correction, in words, or the source as it is. */
export function prefillSource(t: Translate, source: string): string {
  const key = `correction.source.${source}`;
  return isMessageKey(key) ? t(key) : source;
}
