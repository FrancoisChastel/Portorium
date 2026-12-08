import { describe, expect, it } from 'vitest';
import { EXAMPLE, findingType, taxonomyDocument } from '../test/fixtures';
import { asTaxonomyDocument } from './taxonomyGuard';

describe('asTaxonomyDocument', () => {
  it('accepts the example taxonomy and a small one', () => {
    expect(asTaxonomyDocument(EXAMPLE)).toBe(EXAMPLE);
    expect(asTaxonomyDocument(taxonomyDocument())).not.toBeNull();
  });

  it('accepts values it does not know yet, so they can be shown as they are', () => {
    const document = taxonomyDocument({
      types: [
        findingType('VAL.001', {
          fields: [{ name: 'colour', type: 'colour' as never, required: false, label: { en: 'Colour', fr: 'Couleur' } }],
          correctable_from: [{ field: 'line.colour' as never, direction: 'sideways' as never, prefill: {} }],
          severity: 'critical' as never,
        }),
      ],
    });

    expect(asTaxonomyDocument(document)).toBe(document);
  });

  it.each([
    ['not an object', 'text'],
    ['no languages', { ...taxonomyDocument(), languages: [] }],
    ['a label that is not text', { ...taxonomyDocument(), categories: [{ code: 'VAL', label: 'Valuation', description: {} }] }],
    ['a type without code', { ...taxonomyDocument(), types: [{ ...findingType(), code: 7 }] }],
    ['fields that are not a list', { ...taxonomyDocument(), types: [{ ...findingType(), fields: {} }] }],
    ['an option without value', { ...taxonomyDocument(), types: [findingType('QTY.003', { fields: [{ name: 'unit', type: 'enum', required: true, label: { en: 'Unit' }, options: [{ label: { en: 'kg' } } as never] }] })] }],
    ['a reference without verified', { ...taxonomyDocument(), types: [{ ...findingType(), wco_ref: { text: 'x' } }] }],
  ])('refuses %s', (_case, value) => {
    expect(asTaxonomyDocument(value)).toBeNull();
  });
});
