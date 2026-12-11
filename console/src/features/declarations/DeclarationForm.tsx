import type { ReactNode } from 'react';
import { isMessageKey, localeOf, type MessageKey } from '../../i18n/catalogue';
import { useI18n } from '../../i18n/I18nProvider';
import { mainLineOf, totalsOf, type Line, type Snapshot } from '../../lib/declaration';
import type { Area } from '../../lib/reasons';
import { formatAmount, formatDay, formatMeasure } from './format';
import { Marks } from './Mark';

type MarksByArea = ReadonlyMap<Area, readonly number[]>;

interface BoxProps {
  readonly label: string;
  readonly marks?: readonly number[] | undefined;
  readonly children: ReactNode;
  readonly wide?: boolean;
}

/** One box of the form: a label above its value, highlighted when a point to check is about it. */
function Box({ label, marks, children, wide = false }: BoxProps) {
  const marked = marks !== undefined && marks.length > 0;
  return (
    <div className={['box', marked ? 'box--marked' : '', wide ? 'box--wide' : ''].filter(Boolean).join(' ')}>
      <dt className="box__label">
        {label}
        <Marks numbers={marks} />
      </dt>
      <dd className="box__value">{children}</dd>
    </div>
  );
}

function useCountry(): (code: string | null | undefined) => ReactNode {
  const { lang } = useI18n();
  const names = new Intl.DisplayNames([localeOf(lang)], { type: 'region', fallback: 'code' });
  return (code) => {
    if (!code) {
      return '—';
    }
    return (
      <span className="country">
        <span className="mono">{code}</span> <span className="country__name">{names.of(code)}</span>
      </span>
    );
  };
}

function documentKind(kind: string): MessageKey | null {
  const key = `document.${kind}`;
  return isMessageKey(key) ? key : null;
}

/** The declaration, laid out like the form officers know, with the points to check marked on it. */
export function DeclarationForm({ snapshot, marks }: { snapshot: Snapshot; marks: MarksByArea }) {
  const { t, tp, lang } = useI18n();
  const country = useCountry();
  const totals = totalsOf(snapshot);
  const flowKey = `flow.${snapshot.flow}`;
  const flow = isMessageKey(flowKey) ? t(flowKey) : snapshot.flow;
  const containers = snapshot.container_ids?.length ?? 0;
  const declarant = snapshot.declarant;
  const exporter = snapshot.exporter;

  return (
    <section className="card form" aria-labelledby="form-heading">
      <h2 className="card-title form__title" id="form-heading">
        {t('declaration.form')}
      </h2>
      <dl className="form__boxes">
        <Box label={t('party.importer')} marks={marks.get('importer')}>
          <span className="box__main">{snapshot.importer.name}</span>
          <span className="box__more">
            {[snapshot.importer.id, snapshot.importer.registered_on ? t('party.registered', { date: formatDay(lang, snapshot.importer.registered_on) }) : null]
              .filter(Boolean)
              .join(' · ')}
          </span>
        </Box>
        <Box label={t('party.declarant')} marks={marks.get('declarant')}>
          <span className="box__main">{declarant?.name ?? '—'}</span>
          {declarant?.id ? <span className="box__more mono">{declarant.id}</span> : null}
        </Box>
        <Box label={t('party.exporter')} marks={marks.get('exporter')}>
          <span className="box__main">{exporter?.name ?? '—'}</span>
          {exporter?.id ? <span className="box__more mono">{exporter.id}</span> : null}
        </Box>
        <Box label={t('declaration.procedure')} marks={[...(marks.get('procedure') ?? []), ...(marks.get('office') ?? [])]}>
          <span className="box__main">
            {flow}
            {snapshot.regime_code ? <span className="mono"> · {snapshot.regime_code}</span> : null}
          </span>
          <span className="box__more">{t('declaration.office', { office: snapshot.office })}</span>
        </Box>
      </dl>
      <dl className="form__figures">
        <Box label={t('declaration.customsValue')} marks={[...(marks.get('value') ?? []), ...(marks.get('fob') ?? []), ...(marks.get('cif') ?? [])]}>
          <span className="box__figure mono">
            {formatAmount(lang, totals.value)} <span className="box__unit">{snapshot.currency}</span>
          </span>
          <span className="box__more">
            {[
              snapshot.fob_value ? t('declaration.fob', { value: formatAmount(lang, snapshot.fob_value) }) : null,
              snapshot.cif_value ? t('declaration.cif', { value: formatAmount(lang, snapshot.cif_value) }) : null,
            ]
              .filter(Boolean)
              .join(' · ')}
          </span>
        </Box>
        <Box label={t('declaration.grossWeight')} marks={[...(marks.get('weight') ?? []), ...(marks.get('lines') ?? []), ...(marks.get('containers') ?? [])]}>
          <span className="box__figure mono">
            {formatMeasure(lang, totals.weight)} <span className="box__unit">kg</span>
          </span>
          <span className="box__more">
            {tp('declaration.lineCount', snapshot.line_items.length)} · {tp('declaration.containerCount', containers)}
          </span>
        </Box>
        {/* The declaration's own country of origin, for all its goods; each line may also give one. */}
        <Box label={t('declaration.origin')} marks={marks.get('origin')}>
          {snapshot.origin_country ? (
            <span className="box__main">{country(snapshot.origin_country)}</span>
          ) : (
            <span className="box__more">{t('declaration.origin.none')}</span>
          )}
        </Box>
        <Box label={t('declaration.valuePerKg')} marks={marks.get('valuePerKg')}>
          <span className="box__figure mono">
            {totals.valuePerKg === null ? '—' : formatAmount(lang, totals.valuePerKg.toFixed(4))}{' '}
            <span className="box__unit">{snapshot.currency}</span>
          </span>
          <span className="box__more">{t('declaration.valuePerKg.how')}</span>
        </Box>
      </dl>
      <LinesTable snapshot={snapshot} marks={marks} value={totals.value} weight={totals.weight} country={country} />
      <Documents snapshot={snapshot} />
    </section>
  );
}

interface LinesProps {
  readonly snapshot: Snapshot;
  readonly marks: MarksByArea;
  readonly value: string;
  readonly weight: string;
  readonly country: (code: string | null | undefined) => ReactNode;
}

function cellMarks(marks: MarksByArea, isMain: boolean, all: Area, main: Area): readonly number[] {
  return [...(marks.get(all) ?? []), ...(isMain ? (marks.get(main) ?? []) : [])].sort((a, b) => a - b);
}

function LinesTable({ snapshot, marks, value, weight, country }: LinesProps) {
  const { t, lang } = useI18n();
  const main = mainLineOf(snapshot);
  return (
    <div className="table-wrap lines-wrap">
      <table className="table lines">
        <caption className="lines__caption">{t('declaration.lines')}</caption>
        <thead>
          <tr>
            <th scope="col" className="lines__no">
              {t('lines.no')}
            </th>
            <th scope="col">{t('lines.goods')}</th>
            <th scope="col">{t('lines.hs')}</th>
            <th scope="col">{t('lines.origin')}</th>
            <th scope="col" className="lines__number">
              {t('lines.quantity')}
            </th>
            <th scope="col" className="lines__number">
              {t('lines.weight')}
            </th>
            <th scope="col" className="lines__number">
              {t('lines.value', { currency: snapshot.currency })}
            </th>
          </tr>
        </thead>
        <tbody>
          {snapshot.line_items.map((line: Line) => {
            const isMain = line === main;
            const hs = cellMarks(marks, isMain, 'lineHs', 'mainLineHs');
            const origin = cellMarks(marks, isMain, 'lineOrigin', 'mainLineOrigin');
            const lineValue = cellMarks(marks, isMain, 'lineValue', 'mainLineValue');
            return (
              <tr key={line.line_no}>
                <th scope="row" className="lines__no mono">
                  {line.line_no}
                </th>
                <td>{line.description}</td>
                <td className={hs.length ? 'cell--marked' : undefined}>
                  <span className="mono">{line.hs_code}</span>
                  <Marks numbers={hs} />
                </td>
                <td className={origin.length ? 'cell--marked' : undefined}>
                  {country(line.origin_country)}
                  <Marks numbers={origin} />
                </td>
                <td className="lines__number mono">
                  {line.quantity ? `${formatMeasure(lang, line.quantity)}${line.unit ? ` ${line.unit}` : ''}` : '—'}
                </td>
                <td className="lines__number mono">{formatMeasure(lang, line.gross_weight_kg)}</td>
                <td className={`lines__number mono${lineValue.length ? ' cell--marked' : ''}`}>
                  {formatAmount(lang, line.customs_value)}
                  <Marks numbers={lineValue} />
                </td>
              </tr>
            );
          })}
        </tbody>
        <tfoot>
          <tr>
            <th scope="row" colSpan={5}>
              {t('lines.total')}
            </th>
            <td className="lines__number mono">{formatMeasure(lang, weight)}</td>
            <td className="lines__number mono">{formatAmount(lang, value)}</td>
          </tr>
        </tfoot>
      </table>
    </div>
  );
}

function Documents({ snapshot }: { snapshot: Snapshot }) {
  const { t, lang } = useI18n();
  const documents = snapshot.documents ?? [];
  return (
    <div className="documents">
      <h3 className="documents__title">
        {t('declaration.documents')} <span className="documents__count">{documents.length}</span>
      </h3>
      {documents.length === 0 ? (
        <p className="muted">{t('declaration.documents.none')}</p>
      ) : (
        <ul role="list" className="documents__list">
          {documents.map((document, index) => {
            const kind = documentKind(document.kind);
            return (
              // Two documents may share a kind and a number (another date, another issuer).
              <li key={index} className="document">
                <span className="document__kind">{kind ? t(kind) : document.kind}</span>
                <span className="document__number mono">{document.number}</span>
                <span className="document__more">
                  {[document.date ? formatDay(lang, document.date) : null, document.issuer].filter(Boolean).join(' · ')}
                </span>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
