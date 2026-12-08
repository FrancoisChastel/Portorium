import { describe, expect, it } from 'vitest';
import { EXAMPLE, findingType, taxonomyDocument } from '../test/fixtures';
import { fold, matchesQuery, searchTypes } from './search';

const codes = (types: readonly { code: string }[]) => types.map((type) => type.code);

describe('fold', () => {
  it('removes accents, case and ligatures', () => {
    expect(fold('Sous-ÉVALUATION')).toBe('sous-evaluation');
    expect(fold('Œuvre contrefaite')).toBe('oeuvre contrefaite');
    expect(fold('  plusieurs   espaces ')).toBe('plusieurs espaces');
    expect(fold('l’origine')).toBe("l'origine");
  });
});

describe('matchesQuery', () => {
  const type = findingType();

  it('finds a type by its code, label or keywords in the current language', () => {
    expect(matchesQuery(type, 'val.001', 'en')).toBe(true);
    expect(matchesQuery(type, 'undervaluation', 'en')).toBe(true);
    expect(matchesQuery(type, 'low price', 'en')).toBe(true);
    expect(matchesQuery(type, 'minoration', 'fr')).toBe(true);
  });

  it('ignores accents in the query and in the text', () => {
    expect(matchesQuery(type, 'sous evaluation', 'fr')).toBe(true);
    expect(matchesQuery(type, 'SOUS-ÉVALUATION', 'fr')).toBe(true);
    expect(matchesQuery(findingType('QTY.003', { keywords: { fr: ['œuvre'] } }), 'oeuvre', 'fr')).toBe(true);
  });

  it('looks only at the current language', () => {
    expect(matchesQuery(type, 'minoration', 'en')).toBe(false);
    expect(matchesQuery(type, 'low price', 'fr')).toBe(false);
  });

  it('needs every word of the query', () => {
    expect(matchesQuery(type, 'low smuggling', 'en')).toBe(false);
  });

  it('does not search descriptions', () => {
    expect(matchesQuery(type, 'below', 'en')).toBe(false);
  });

  it('matches everything when the query is blank', () => {
    expect(searchTypes(taxonomyDocument().types, '   ', 'en')).toHaveLength(3);
  });
});

describe('searchTypes on the example taxonomy', () => {
  it('finds the under- and over-valuations by a French word typed without accents', () => {
    const found = codes(searchTypes(EXAMPLE.types, 'evaluation', 'fr'));

    expect(found).toEqual(expect.arrayContaining(['VAL.001', 'VAL.002']));
  });

  it('finds counterfeits by an English keyword', () => {
    expect(codes(searchTypes(EXAMPLE.types, 'counterfeit', 'en'))).toContain('IPR.001');
  });
});
