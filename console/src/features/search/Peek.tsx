import { ChannelMark } from '../../components/ui/ChannelMark';
import { Icon } from '../../components/ui/Icon';
import { InspectionStatus } from '../../components/ui/InspectionStatus';
import { Said } from '../../components/ui/Said';
import { problemKey } from '../../components/ui/problemText';
import { formatDateTime } from '../../i18n/catalogue';
import { useI18n } from '../../i18n/I18nProvider';
import { snapshotOf, totalsOf } from '../../lib/declaration';
import { useAmount } from '../declarations/format';
import { useDeclaration } from '../declarations/queries';
import { useWords } from '../labels/queries';

/**
 * A declaration's summary, beside the search results: enough to recognise it, without leaving.
 * For an officer it names no trader; analysts and auditors see the importer too.
 */
export function Peek({ declarationId, onOpen }: { declarationId: string; onOpen: (id: string) => void }) {
  const { t, tp, lang } = useI18n();
  const words = useWords();
  const amount = useAmount();
  const declaration = useDeclaration(declarationId);
  const read = declaration.data;
  const snapshot = read ? snapshotOf(read.declaration) : null;

  let body;
  if (declaration.isPending) {
    body = <p className="peek__note">{t('peek.loading')}</p>;
  } else if (declaration.isError) {
    body = <p className="peek__note">{t(problemKey(declaration.error))}</p>;
  } else if (!read || !snapshot) {
    body = <p className="peek__note">{t('declaration.unreadable')}</p>;
  } else {
    const shown = read.instruction;
    const totals = totalsOf(snapshot);
    body = (
      <>
        <p className="peek__sub">
          {t('peek.sub', {
            version: read.latest_version,
            office: read.office,
            lodged: formatDateTime(lang, snapshot.registered_at),
          })}
        </p>
        {shown ? (
          <p className="peek__do">
            <strong>
              <Said said={words.headline(shown.channel, shown.control_type, shown.channel_rank)} />
            </strong>
            <ChannelMark rank={shown.channel_rank} name={words.channel(shown.channel)} />
          </p>
        ) : null}
        <dl className="peek__facts">
          {/* A list an officer can scan names no trader: what to inspect is chosen by "start
              next", not by who declared (ADR 0013). The declaration's page names them. */}
          {read.view === 'officer' ? null : (
            <div>
              <dt>{t('party.importer')}</dt>
              <dd>{snapshot.importer.name}</dd>
            </div>
          )}
          <div>
            <dt>{t('peek.goods')}</dt>
            <dd>
              {tp('peek.lines', snapshot.line_items.length)} · {snapshot.line_items[0]?.description}
            </dd>
          </div>
          <div>
            <dt>{t('declaration.customsValue')}</dt>
            <dd className="mono">{amount(totals.value, snapshot.currency)}</dd>
          </div>
          {read.inspection ? (
            <div>
              <dt>{t('peek.inspection')}</dt>
              <dd>
                <InspectionStatus status={read.inspection.status} />
              </dd>
            </div>
          ) : null}
        </dl>
        <button type="button" className="button button--secondary peek__open" onClick={() => onOpen(declarationId)}>
          {t('peek.open')}
          <Icon name="arrowRight" />
        </button>
      </>
    );
  }

  return (
    <aside className="peek" aria-labelledby="peek-title">
      <p className="label">{t('peek.label')}</p>
      <h3 className="peek__title mono" id="peek-title">
        {declarationId}
      </h3>
      {body}
    </aside>
  );
}
