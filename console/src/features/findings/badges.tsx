import { Icon } from '../../components/ui/Icon';
import type { MessageKey } from '../../i18n/catalogue';
import { useT } from '../../i18n/I18nProvider';
import { statusOf, type FindingType, type VersionStatus } from '../../lib/taxonomy';
import { severityText, severityTone, type Translate } from './words';

const PILL_TONE = { high: 'pill--bad', medium: 'pill--todo', low: 'pill--na', none: 'pill--na' } as const;

function infractionText(t: Translate, type: FindingType): string {
  if (!type.infraction) {
    return t('type.notInfraction');
  }
  if (type.severity === 'none') {
    return t('type.infraction');
  }
  return t('type.infractionWith', { severity: severityText(t, type.severity) });
}

/**
 * Whether a finding of this type is an infraction, and how serious it is by default: a pill,
 * or in lists a square marker in the severity's colour, always with its words.
 */
export function InfractionBadge({ type, compact = false }: { type: FindingType; compact?: boolean }) {
  const t = useT();
  const text = infractionText(t, type);
  const tone = type.infraction ? severityTone(type.severity) : 'none';
  if (compact) {
    return <span className={`severity severity--${tone}`}>{text}</span>;
  }
  return <span className={`pill ${PILL_TONE[tone]}`}>{text}</span>;
}

/** A type tied to one line of the declaration. */
export function LineMarker() {
  const t = useT();
  return (
    <span className="line-marker" title={t('type.perLine.help')}>
      <Icon name="lines" />
      {t('type.perLine')}
    </span>
  );
}

const STATUS: Readonly<Record<VersionStatus, { tone: string; label: MessageKey }>> = {
  draft: { tone: 'pill--todo', label: 'status.draft' },
  active: { tone: 'pill--ok', label: 'status.active' },
  superseded: { tone: 'pill--na', label: 'status.superseded' },
  rejected: { tone: 'pill--bad', label: 'status.rejected' },
};

export function StatusPill({ status }: { status: string }) {
  const t = useT();
  const { tone, label } = STATUS[statusOf(status)];
  return <span className={`pill ${tone}`}>{t(label)}</span>;
}

export function ChangeTag({ mark }: { mark: 'added' | 'changed' }) {
  const t = useT();
  return <span className={`tag tag--${mark}`}>{t(mark === 'added' ? 'changes.tag.added' : 'changes.tag.changed')}</span>;
}
