import type { ReactNode } from 'react';
import { formatNumber, isMessageKey, localeOf } from '../../i18n/catalogue';
import { useI18n } from '../../i18n/I18nProvider';
import { callsOf, resultOf, type Outcome } from '../../lib/decisionResult';
import { Icon } from '../../components/ui/Icon';
import { useWords } from '../labels/queries';
import type { DeclarationRead, DeclarationVersion } from './types';

/**
 * How each version was decided, for analysts and auditors only: the full view, with the outcome
 * before random selection, what decided it and the random draw, shown honestly. An officer's
 * screen never shows it (ADR 0013): the API gives officers no full view to show.
 */
export function DecisionDetails({ read }: { read: DeclarationRead }) {
  const { t } = useI18n();
  return (
    <section className="card details" aria-labelledby="details-heading">
      <h2 className="card-title" id="details-heading">
        {t('details.title')}
      </h2>
      <p className="details__lede">{t('details.lede')}</p>
      {read.versions.map((item, index) => (
        <details key={item.version} className="details__version" open={index === 0}>
          <summary>
            <Icon name="chevron" />
            {t('declaration.version', { version: item.version })}
          </summary>
          <VersionDetails item={item} />
        </details>
      ))}
    </section>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function VersionDetails({ item }: { item: DeclarationVersion }) {
  const { t, lang } = useI18n();
  const words = useWords();
  const decision = item.decision;
  if (!('result' in decision)) {
    return null;
  }
  const result = resultOf(decision.result);
  if (!result) {
    return <p className="muted">{t('details.unreadable')}</p>;
  }
  const outcome = (value: Outcome) => `${words.channel(value.channel).name} · ${words.controlType(value.control_type).name}`;
  const layerKey = `details.layer.${result.basis.layer}`;
  const percent = (value: number) =>
    new Intl.NumberFormat(localeOf(lang), { style: 'percent', maximumFractionDigits: 2 }).format(value);
  return (
    <dl className="details__facts">
      <Fact label={t('details.outcome')}>{outcome(result.outcome)}</Fact>
      <Fact label={t('details.baseline')}>{outcome(result.baseline)}</Fact>
      <Fact label={t('details.basis')}>
        {isMessageKey(layerKey) ? t(layerKey) : result.basis.layer}
        {result.basis.rule_ids.length > 0 ? <code className="details__codes"> {result.basis.rule_ids.join(', ')}</code> : null}
        {result.basis.signals.length > 0 ? <code className="details__codes"> {result.basis.signals.join(', ')}</code> : null}
      </Fact>
      <Fact label={t('details.random')}>
        <strong>{result.random.selected ? t('details.random.yes') : t('details.random.no')}</strong>{' '}
        <span className="details__more">
          {t('details.random.how', {
            draw: formatNumber(lang, Math.round(result.random.draw * 10_000) / 10_000),
            rate: percent(result.random.rate),
            segment: result.random.segment,
          })}
        </span>
      </Fact>
      {result.standing ? (
        <Fact label={t('details.standing')}>
          {t('details.standing.how', { version: result.standing.since_version })}{' '}
          {result.unheld ? <span className="details__more">{t('details.unheld', { outcome: outcome(result.unheld) })}</span> : null}
        </Fact>
      ) : null}
      <Fact label={t('details.rules')}>
        {result.rule_hits.length === 0 ? (
          t('details.none')
        ) : (
          <ul role="list" className="details__list">
            {result.rule_hits.map((hit) => (
              <li key={`${hit.rule_id}@${hit.version}`}>
                {hit.title} → {outcome(hit)}
                {hit.mandatory ? ` · ${t('details.mandatory')}` : ''}{' '}
                <code className="details__codes">
                  {hit.rule_id} v{hit.version}
                </code>
              </li>
            ))}
          </ul>
        )}
      </Fact>
      <Fact label={t('details.services')}>
        {callsOf(decision.plugin_calls).length === 0 ? (
          t('details.none')
        ) : (
          <ul role="list" className="details__list">
            {callsOf(decision.plugin_calls).map((call) => (
              <li key={call.plugin_id}>
                {words.service(call.plugin_id)} <code className="details__codes">{call.plugin_version}</code> ·{' '}
                {call.status === 'ok' ? t('details.call.ok') : t('details.call.failed', { status: call.status })}
              </li>
            ))}
          </ul>
        )}
      </Fact>
      {result.warnings.length > 0 ? (
        <Fact label={t('details.warnings')}>
          <ul role="list" className="details__list">
            {result.warnings.map((warning) => (
              <li key={warning}>{warning}</li>
            ))}
          </ul>
        </Fact>
      ) : null}
      <Fact label={t('details.versions')}>
        <span className="mono details__recorded">{t('details.versions.how', { policy: decision.policy_version, engine: decision.engine_version, seed: decision.seed_id })}</span>
      </Fact>
    </dl>
  );
}
