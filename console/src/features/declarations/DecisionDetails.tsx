import type { ReactNode } from 'react';
import { formatNumber, isMessageKey, localeOf } from '../../i18n/catalogue';
import { useI18n } from '../../i18n/I18nProvider';
import { callsOf, resultOf, type Outcome } from '../../lib/decisionResult';
import { Icon } from '../../components/ui/Icon';
import { Said } from '../../components/ui/Said';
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
  const outcome = (value: Outcome) => (
    <>
      <Said said={words.channel(value.channel)} /> · <Said said={words.controlType(value.control_type)} />
    </>
  );
  const layerKey = `details.layer.${result.basis.layer}`;
  const percent = (value: number) =>
    new Intl.NumberFormat(localeOf(lang), { style: 'percent', maximumFractionDigits: 2 }).format(value);
  const held = result.standing ?? null;
  // The standing raises the channel and the control type separately: the outcome is the version's
  // own when neither part was below the standing.
  const raised =
    result.unheld !== undefined &&
    (result.unheld.channel !== result.outcome.channel || result.unheld.control_type !== result.outcome.control_type);
  const basis = (
    <>
      {t('details.basis', { basis: isMessageKey(layerKey) ? t(layerKey) : result.basis.layer })}
      {result.basis.rule_ids.length > 0 ? <code className="details__codes"> {result.basis.rule_ids.join(', ')}</code> : null}
      {result.basis.signals.length > 0 ? <code className="details__codes"> {result.basis.signals.join(', ')}</code> : null}
    </>
  );
  // A held version's outcome is the control a lower version was given (ADR 0015); its own
  // content gave the outcome before the standing (unheld), and before random selection (baseline).
  return (
    <dl className="details__facts">
      <Fact label={t('details.outcome')}>
        {outcome(result.outcome)}
        {held ? (
          <span className="details__more">
            {' '}
            {raised
              ? t('details.outcome.held', { version: held.since_version })
              : t('details.outcome.notRaised', { version: held.since_version })}
          </span>
        ) : null}
      </Fact>
      {raised && result.unheld ? <Fact label={t('details.own')}>{outcome(result.unheld)}</Fact> : null}
      <Fact label={held ? t('details.baseline.own') : t('details.baseline')}>
        {outcome(result.baseline)} <span className="details__more">{basis}</span>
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
      <Fact label={t('details.rules')}>
        {result.rule_hits.length === 0 ? (
          t('details.rules.none')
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
          t('details.services.none')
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
            {result.warnings.map((warning, index) => (
              <li key={index}>{warning}</li>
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
