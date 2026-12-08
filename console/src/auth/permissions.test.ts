import { describe, expect, it } from 'vitest';
import { can } from './permissions';
import roles from './roles.json';

describe('can', () => {
  it('follows the API role table', () => {
    expect(can(['risk_admin'], 'taxonomy:approve')).toBe(true);
    expect(can(['verifier'], 'outcomes:read')).toBe(true);
    expect(can(['verifier'], 'taxonomy:write')).toBe(false);
    expect(can(['integrator'], 'outcomes:read')).toBe(false);
  });

  it('grants nothing for an unknown role', () => {
    expect(can(['superuser'], 'outcomes:read')).toBe(false);
  });

  it('knows every permission the console depends on', () => {
    const granted = new Set(Object.values(roles).flat());
    expect(['outcomes:read', 'taxonomy:write', 'taxonomy:approve'].filter((name) => !granted.has(name))).toEqual([]);
  });
});
