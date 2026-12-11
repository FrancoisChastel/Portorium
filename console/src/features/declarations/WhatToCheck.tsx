import { Icon } from '../../components/ui/Icon';
import { useI18n } from '../../i18n/I18nProvider';
import {
  earlierVersions,
  expectationKey,
  featureKey,
  outOf100,
  ruleReferred,
  valueText,
  type NumberedPoint,
  type PointsToCheck,
  type Trigger,
} from '../../lib/reasons';
import { useWords } from '../labels/queries';
import type { Instruction } from './types';

/**
 * "What to check": the points an inspection follows, numbered as they are marked on the
 * declaration, in plain words first and codes second. Nothing here records the draw, and with no
 * point the officer inspects as usual; that a controlled declaration with no point was a random
 * check stays inferable, as ADR 0013 accepts.
 */
interface WhatToCheckProps {
  readonly instruction: Instruction | null;
  readonly check: PointsToCheck;
  /** The version of the declaration on the page. */
  readonly shownVersion: number;
}

export function WhatToCheck({ instruction, check, shownVersion }: WhatToCheckProps) {
  const { t } = useI18n();
  const words = useWords();
  return (
    <section className="card check" aria-labelledby="check-heading">
      <h2 className="card-title" id="check-heading">
        {t('check.title')}
      </h2>
      {instruction === null ? (
        <p className="check__none">{t('check.notShown')}</p>
      ) : check.points.length === 0 ? (
        <p className="check__none">{instruction.channel_rank?.rank === 0 ? t('check.nothing') : t('check.asUsual')}</p>
      ) : (
        <ol role="list" className="check__points">
          {check.points.map((point) => (
            <PointItem key={point.number} point={point} shownVersion={shownVersion} />
          ))}
        </ol>
      )}
      {earlierVersions(check.points, shownVersion).map((version) => (
        <p key={version} className="check__earlier">
          {t('check.earlier', { version, shown: shownVersion })}
        </p>
      ))}
      {check.standsSince !== null ? (
        <p className="notice notice--info check__note">
          <Icon name="info" />
          <span>
            <strong>{t('check.standing', { version: check.standsSince })}</strong> {t('check.standing.why')}
          </span>
        </p>
      ) : null}
      {instruction?.services_unavailable.map((service) => (
        <p key={service} className="notice notice--todo check__note">
          <Icon name="alert" />
          <span>{t('check.unavailable', { service: words.service(service) })}</span>
        </p>
      ))}
    </section>
  );
}

function PointItem({ point, shownVersion }: { point: NumberedPoint; shownVersion: number }) {
  const { t } = useI18n();
  const words = useWords();
  const { reason, number } = point;
  const earlier = reason.from_version !== shownVersion;
  return (
    <li className="point">
      <span className="point__number">
        <span className="visually-hidden">{t('check.point')} </span>
        {number}
      </span>
      {earlier ? <span className="point__from">{t('check.fromVersion', { version: reason.from_version })}</span> : null}
      {reason.kind === 'rule' ? (
        <div className="point__body">
          <h3 className="point__title">{reason.title}</h3>
          <ul className="point__conditions">
            {reason.triggers.map((trigger, index) => (
              // A rule may test the same field twice: the condition's place is its identity.
              <Condition key={index} trigger={trigger} />
            ))}
          </ul>
          <p className="point__source">{t('check.rule', { rule: reason.rule_id, version: reason.version })}</p>
        </div>
      ) : (
        <div className="point__body">
          <h3 className="point__title">{t('check.signal.title', { service: words.service(reason.plugin_id) })}</h3>
          <p className="point__conditions">{t('check.signal.score', { score: outOf100(reason.score) })}</p>
          <p className="point__source">
            <code>{reason.signal}</code>
          </p>
        </div>
      )}
    </li>
  );
}

/** One condition of a rule, as a sentence: what the declaration says, then what the rule looks for. */
function Condition({ trigger }: { trigger: Trigger }) {
  const { t, lang } = useI18n();
  const referred = ruleReferred(trigger);
  if (referred !== null) {
    return (
      <li className="condition">
        <span>{t(trigger.op === 'not_fired' ? 'check.ruleNotFired' : 'check.ruleFired', { rule: referred })}</span>{' '}
        <code className="condition__code">{trigger.field}</code>
      </li>
    );
  }
  const feature = featureKey(trigger.field);
  const expectation = expectationKey(trigger.op);
  const expected = valueText(trigger.expected, lang);
  return (
    <li className="condition">
      <span>
        {t('check.condition', { feature: feature ? t(feature) : trigger.field, actual: valueText(trigger.actual, lang) })}{' '}
        {expectation ? t(expectation, { expected }) : t('looksFor.other', { op: trigger.op, expected })}
      </span>{' '}
      <code className="condition__code">{trigger.field}</code>
    </li>
  );
}
