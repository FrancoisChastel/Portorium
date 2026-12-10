/** How long something has waited, in the largest units that read well: minutes, hours, days. */
export type Waited =
  | { readonly unit: 'justNow' }
  | { readonly unit: 'minutes'; readonly minutes: number }
  | { readonly unit: 'hours'; readonly hours: number; readonly minutes: number }
  | { readonly unit: 'days'; readonly days: number; readonly hours: number };

const MINUTE = 60_000;
const MINUTES_PER_HOUR = 60;
const HOURS_PER_DAY = 24;

export function waitedSince(sinceIso: string, now: Date): Waited {
  const minutes = Math.floor((now.getTime() - new Date(sinceIso).getTime()) / MINUTE);
  if (!Number.isFinite(minutes) || minutes < 1) {
    return { unit: 'justNow' };
  }
  if (minutes < MINUTES_PER_HOUR) {
    return { unit: 'minutes', minutes };
  }
  const hours = Math.floor(minutes / MINUTES_PER_HOUR);
  if (hours < HOURS_PER_DAY) {
    return { unit: 'hours', hours, minutes: minutes % MINUTES_PER_HOUR };
  }
  return { unit: 'days', days: Math.floor(hours / HOURS_PER_DAY), hours: hours % HOURS_PER_DAY };
}
