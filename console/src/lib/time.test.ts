import { describe, expect, it } from 'vitest';
import { waitedSince } from './time';

const NOW = new Date('2026-12-10T12:00:00Z');

describe('how long something has waited', () => {
  it('reads in minutes, then hours and minutes, then days and hours', () => {
    expect(waitedSince('2026-12-10T11:59:30Z', NOW)).toEqual({ unit: 'justNow' });
    expect(waitedSince('2026-12-10T11:15:00Z', NOW)).toEqual({ unit: 'minutes', minutes: 45 });
    expect(waitedSince('2026-12-10T08:50:00Z', NOW)).toEqual({ unit: 'hours', hours: 3, minutes: 10 });
    expect(waitedSince('2026-12-08T09:00:00Z', NOW)).toEqual({ unit: 'days', days: 2, hours: 3 });
  });

  it('never says a negative time, even when the clocks disagree', () => {
    expect(waitedSince('2026-12-10T12:05:00Z', NOW)).toEqual({ unit: 'justNow' });
    expect(waitedSince('not a date', NOW)).toEqual({ unit: 'justNow' });
  });
});
