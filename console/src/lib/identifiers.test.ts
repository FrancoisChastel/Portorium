import { describe, expect, it } from 'vitest';
import { declarationPath, isIdentifierPrefix } from './identifiers';

describe('declaration numbers', () => {
  it('are searched for only when they could start a number', () => {
    expect(['DEV-2026', 'd', 'NBO/2026/17', 'A.B:C_1']).toEqual(
      ['DEV-2026', 'd', 'NBO/2026/17', 'A.B:C_1'].filter(isIdentifierPrefix),
    );
    expect(['', ' DEV', 'DEV 1', '-1', '%', 'x'.repeat(65)].filter(isIdentifierPrefix)).toEqual([]);
  });

  it('give the address of the declaration page, encoded whole', () => {
    expect(declarationPath('NBO/2026/17')).toBe('/declarations/NBO%2F2026%2F17');
    expect(declarationPath('A/../B')).toBe('/declarations/A%2F..%2FB');
    expect(declarationPath('DEV-2026-000301')).toBe('/declarations/DEV-2026-000301');
  });
});
