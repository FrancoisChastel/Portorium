import type { MessageKey } from '../../i18n/catalogue';
import type { CorrectionMapping, PrefillSource } from '../../lib/taxonomy';

type Translate = (key: MessageKey, vars?: Readonly<Record<string, string>>) => string;

const WHOLE_LINE: Readonly<Partial<Record<CorrectionMapping['field'], MessageKey>>> = {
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
  const path = t(`correction.path.${mapping.field}`);
  return t(`correction.direction.${mapping.direction}`, { path });
}

export function prefillSource(source: PrefillSource): MessageKey {
  return `correction.source.${source}`;
}
