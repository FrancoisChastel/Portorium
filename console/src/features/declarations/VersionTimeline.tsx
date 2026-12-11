import { ChannelMark } from '../../components/ui/ChannelMark';
import { Said } from '../../components/ui/Said';
import { formatDateTime } from '../../i18n/catalogue';
import { useI18n } from '../../i18n/I18nProvider';
import { useWords } from '../labels/queries';
import type { DeclarationRead } from './types';

/** Every decided version, oldest first, each with what it was given. */
export function VersionTimeline({ read }: { read: DeclarationRead }) {
  const { t, lang } = useI18n();
  const words = useWords();
  const versions = [...read.versions].reverse();
  return (
    <section className="card timeline" aria-labelledby="versions-heading">
      <h2 className="card-title" id="versions-heading">
        {t('versions.timeline')}
      </h2>
      <ol role="list" className="timeline__list">
        {versions.map((item) => {
          const { channel, control_type: controlType } = item.decision;
          const latest = item.version === read.latest_version;
          return (
            <li key={item.version} className={latest ? 'timeline__item timeline__item--latest' : 'timeline__item'}>
              <time className="timeline__when" dateTime={item.decided_at}>
                {formatDateTime(lang, item.decided_at)}
              </time>
              <p className="timeline__what">
                <strong>{t('declaration.version', { version: item.version })}</strong>
                {latest ? <span className="timeline__latest">{t('versions.shown')}</span> : null}
              </p>
              <p className="timeline__outcome">
                <ChannelMark rank={item.channel_rank} name={words.channel(channel)} />
                <span>
                  <Said said={words.headline(channel, controlType, item.channel_rank)} />
                </span>
              </p>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
