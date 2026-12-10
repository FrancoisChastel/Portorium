import { formatDateTime } from '../../i18n/catalogue';
import { useI18n } from '../../i18n/I18nProvider';
import { waitedSince } from '../../lib/time';

/** How long something has waited, in words, with the exact time for whoever points at it. */
export function Waited({ since, now = new Date() }: { since: string; now?: Date }) {
  const { t, tp, lang } = useI18n();
  const waited = waitedSince(since, now);
  let words: string;
  switch (waited.unit) {
    case 'justNow':
      words = t('waited.justNow');
      break;
    case 'minutes':
      words = t('waited.minutes', { minutes: waited.minutes });
      break;
    case 'hours':
      words = t('waited.hours', { hours: waited.hours, minutes: waited.minutes });
      break;
    case 'days':
      words = tp('waited.days', waited.days);
      break;
  }
  return (
    <time dateTime={since} title={formatDateTime(lang, since)}>
      {words}
    </time>
  );
}
