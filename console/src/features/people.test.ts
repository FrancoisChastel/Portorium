import { describe, expect, it } from 'vitest';
import { personLabel } from './people';

describe('personLabel', () => {
  it('names a known person with their subject, and leaves others as they are', () => {
    expect(personLabel('admin-a')).toBe('A. Novak (admin-a)');
    expect(personLabel('someone-else')).toBe('someone-else');
  });
});
