import type { components } from '../../api/schema';
import type { MessageKey } from '../../i18n/catalogue';
import { useT } from '../../i18n/I18nProvider';
import { Icon, type IconName } from './Icon';

export type Status = components['schemas']['DeclarationInspection']['status'];

interface Look {
  readonly tone: string;
  readonly icon: IconName;
  readonly label: MessageKey;
}

const LOOK: Readonly<Record<Status, Look>> = {
  none: { tone: 'na', icon: 'minus', label: 'status.none' },
  waiting: { tone: 'todo', icon: 'clock', label: 'status.waiting' },
  open: { tone: 'info', icon: 'pen', label: 'status.open' },
  paused: { tone: 'na', icon: 'pause', label: 'status.paused' },
  pending_external: { tone: 'todo', icon: 'hourglass', label: 'status.pending_external' },
  signed: { tone: 'ok', icon: 'check', label: 'status.signed' },
};

function lookOf(status: string): Look | null {
  return Object.hasOwn(LOOK, status) ? LOOK[status as Status] : null;
}

/** Where an inspection stands, as a word with an icon: never the colour alone. A status the
 * console does not know yet is shown as it is. */
export function InspectionStatus({ status }: { status: string }) {
  const t = useT();
  const look = lookOf(status);
  return (
    <span className={`pill pill--${look?.tone ?? 'na'}`}>
      <Icon name={look?.icon ?? 'minus'} />
      {look ? t(look.label) : status}
    </span>
  );
}
