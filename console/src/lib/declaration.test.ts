import { describe, expect, it } from 'vitest';
import { mainLineOf, snapshotOf, sumOf, totalsOf, type Snapshot } from './declaration';
import { line, snapshot } from '../test/declarations';

describe('a declaration snapshot', () => {
  it('is read when it has the canonical shape, with or without documents', () => {
    const beforeDocuments = Object.fromEntries(Object.entries(snapshot()).filter(([key]) => key !== 'documents'));

    expect(snapshotOf(snapshot())).not.toBeNull();
    expect(snapshotOf(beforeDocuments)).not.toBeNull();
  });

  it('is refused when it has another shape', () => {
    expect(snapshotOf(null)).toBeNull();
    expect(snapshotOf({ ...snapshot(), line_items: [] })).toBeNull();
    expect(snapshotOf({ ...snapshot(), line_items: [{ ...line(1), customs_value: 12 }] })).toBeNull();
    expect(snapshotOf({ ...snapshot(), importer: 'Acme' })).toBeNull();
  });
});

describe('the totals the console works out', () => {
  it('add decimal amounts exactly', () => {
    expect(sumOf(['0.1', '0.2'])).toBe('0.3000');
    expect(sumOf(['12600', '4100.5', '1720.0001'])).toBe('18420.5001');
    expect(sumOf([])).toBe('0.0000');
  });

  it('give the customs value, the gross weight and the value per kilogram', () => {
    const declared: Snapshot = snapshot({
      line_items: [line(1, { customs_value: '12600', gross_weight_kg: '8690' }), line(2, { customs_value: '4100', gross_weight_kg: '3050' })],
    });

    const totals = totalsOf(declared);

    expect([totals.value, totals.weight]).toEqual(['16700.0000', '11740.0000']);
    expect(totals.valuePerKg).toBeCloseTo(1.4225, 4);
  });

  it('have no value per kilogram without a weight', () => {
    expect(totalsOf(snapshot({ line_items: [line(1, { gross_weight_kg: '0' })] })).valuePerKg).toBeNull();
  });
});

describe('the main line', () => {
  it('is the one with the highest customs value, the lowest number breaking ties', () => {
    const lines = [line(1, { customs_value: '100' }), line(2, { customs_value: '900' }), line(3, { customs_value: '900' })];

    expect(mainLineOf(snapshot({ line_items: lines }))?.line_no).toBe(2);
  });
});
