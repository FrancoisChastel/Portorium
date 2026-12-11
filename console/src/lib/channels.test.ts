import { describe, expect, it } from 'vitest';
import { toneOf } from './channels';

describe('the tone of a channel', () => {
  it('comes from its rank in the policy, from calm to alert', () => {
    expect(toneOf({ rank: 0, highest: 2 })).toBe('calm');
    expect(toneOf({ rank: 1, highest: 2 })).toBe('raised');
    expect(toneOf({ rank: 2, highest: 2 })).toBe('alert');
  });

  it('is raised for every channel between the default and the strictest', () => {
    expect([1, 2, 3].map((rank) => toneOf({ rank, highest: 4 }))).toEqual(['raised', 'raised', 'raised']);
    expect(toneOf({ rank: 4, highest: 4 })).toBe('alert');
  });

  it('makes the stricter of two channels the alert', () => {
    expect(toneOf({ rank: 1, highest: 1 })).toBe('alert');
  });

  it('is unknown when the policy does not rank the channel', () => {
    expect(toneOf(null)).toBe('unknown');
    expect(toneOf(undefined)).toBe('unknown');
  });
});
