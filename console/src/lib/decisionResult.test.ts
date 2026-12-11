import { describe, expect, it } from 'vitest';
import { callsOf, resultOf } from './decisionResult';

const RESULT = {
  outcome: { channel: 'orange', control_type: 'documentary' },
  baseline: { channel: 'green', control_type: 'none' },
  basis: { layer: 'default', rule_ids: [], signals: [] },
  random: { selected: true, seed_id: 'dev-seed', segment: 'OFF-01:import', rate: 0.02, draw: 0.0113 },
  rule_hits: [],
  signals: {},
  unavailable_signals: [],
  warnings: [],
};

describe('how a decision was reached', () => {
  it('is read when it has the stored shape, with or without a standing', () => {
    const held = { ...RESULT, unheld: RESULT.baseline, standing: { since_version: 1, channel: 'red', control_type: 'physical', warnings: [] } };

    expect(resultOf(RESULT)?.random.selected).toBe(true);
    expect(resultOf(held)?.standing?.since_version).toBe(1);
  });

  it('is refused when it has another shape', () => {
    expect(resultOf({ ...RESULT, random: { selected: 'yes' } })).toBeNull();
    expect(resultOf(null)).toBeNull();
  });

  it('keeps the services called, or none when they cannot be read', () => {
    expect(callsOf([{ plugin_id: 'p', plugin_version: '1', status: 'timeout', duration_ms: 5 }])).toHaveLength(1);
    expect(callsOf([{ plugin_id: 'p' }])).toEqual([]);
  });
});
