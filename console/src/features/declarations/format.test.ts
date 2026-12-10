import { describe, expect, it } from 'vitest';
import { formatAmount, formatDay, formatMeasure } from './format';

describe('numbers on the declaration', () => {
  it('show amounts with two decimals, in the reader language, without rounding on the way', () => {
    expect(formatAmount('en', '18420.5001')).toBe('18,420.50');
    expect(formatAmount('fr', '18420')).toBe('18 420,00');
    expect(formatAmount('en', '12345678901234567.25')).toBe('12,345,678,901,234,567.25');
  });

  it('show measures with the decimals they have', () => {
    expect(formatMeasure('en', '12700.0000')).toBe('12,700');
    expect(formatMeasure('fr', '0.125')).toBe('0,125');
  });
});

describe('calendar days', () => {
  it('are the day written, whatever the time zone', () => {
    expect(formatDay('en', '2014-05-12')).toBe('12 May 2014');
    expect(formatDay('fr', '2026-11-20')).toBe('20 nov. 2026');
  });
});
