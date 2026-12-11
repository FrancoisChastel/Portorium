import { useI18n } from '../../i18n/I18nProvider';
import type { Said as SaidText } from '../../lib/wording';

/**
 * A text from the deployment's settings, marked with its language when it is not the reader's
 * (WCAG 3.1.2): the settings may have no text in the reader's language, and show their default.
 */
export function Said({ said }: { said: SaidText }) {
  const { lang } = useI18n();
  return said.lang !== null && said.lang !== lang ? <span lang={said.lang}>{said.text}</span> : <>{said.text}</>;
}
