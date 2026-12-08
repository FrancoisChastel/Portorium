import { describe, expect, it } from 'vitest';
import { category, field, findingType, taxonomyDocument, text } from '../test/fixtures';
import { canonical, changeMarks, diffTaxonomies, isUnchanged, type TypePart } from './diff';
import type { FindingType, TaxonomyDocument } from './taxonomy';

function withType(document: TaxonomyDocument, code: string, change: (type: FindingType) => FindingType): TaxonomyDocument {
  return { ...document, types: document.types.map((type) => (type.code === code ? change(type) : type)) };
}

function partsOf(before: TaxonomyDocument, after: TaxonomyDocument): readonly TypePart[] {
  const [change] = diffTaxonomies(before, after).typesChanged;
  return change?.parts ?? [];
}

describe('diffTaxonomies', () => {
  const before = taxonomyDocument();

  it('finds nothing between equal documents, whatever their key order', () => {
    const reordered = JSON.parse(canonical(before)) as TaxonomyDocument;

    expect(isUnchanged(diffTaxonomies(before, reordered))).toBe(true);
  });

  it('lists types added and removed', () => {
    const after = { ...before, types: [...before.types.slice(1), findingType('VAL.009')] };

    const diff = diffTaxonomies(before, after);

    expect(diff.typesAdded.map((type) => type.code)).toEqual(['VAL.009']);
    expect(diff.typesRemoved.map((type) => type.code)).toEqual(['VAL.001']);
    expect(diff.typesChanged).toEqual([]);
  });

  it('names the language of a reworded label, with before and after', () => {
    const after = withType(before, 'VAL.001', (type) => ({ ...type, label: text('Undervaluation', 'Minoration de valeur') }));

    expect(partsOf(before, after)).toEqual([
      { kind: 'label', language: 'fr', before: 'Sous-évaluation', after: 'Minoration de valeur' },
    ]);
  });

  it('reports a keyword added in one language', () => {
    const after = withType(before, 'VAL.001', (type) => ({
      ...type,
      keywords: { ...type.keywords, en: [...(type.keywords?.en ?? []), 'under-invoicing'] },
    }));

    expect(partsOf(before, after)).toEqual([
      { kind: 'keywords', language: 'en', added: ['under-invoicing'], removed: [] },
    ]);
  });

  it('reports fields added, removed and changed', () => {
    const container = field('container_id', { type: 'string', label: text('Container', 'Conteneur') });
    const after = withType(before, 'VAL.001', (type) => ({
      ...type,
      fields: [
        ...(type.fields ?? []).filter((item) => item.name !== 'comment').map((item) =>
          item.name === 'found_value' ? { ...item, required: false } : item,
        ),
        container,
      ],
    }));

    const kinds = partsOf(before, after).map((part) => part.kind);

    expect(kinds).toEqual(['field-changed', 'field-added', 'field-removed']);
  });

  it('reports the summary, the mappings, the conflicts, the reference and the severity', () => {
    const after = withType(before, 'VAL.001', (type) => ({
      ...type,
      severity: 'medium',
      summary: { ...type.summary, en: 'Line {line_no}: value too low' },
      correctable_from: [],
      conflicts: [],
      wco_ref: { text: 'WTO Valuation Agreement, Article 1', verified: true },
    }));

    const kinds = partsOf(before, after).map((part) => part.kind);

    expect(kinds).toEqual(['severity', 'summary', 'mapping-removed', 'conflicts', 'reference']);
  });

  it('reports a category relabelled and a language added', () => {
    const after = {
      ...before,
      languages: [...before.languages, 'es'],
      categories: [category('VAL', { label: text('Customs value', 'Valeur en douane') }), ...before.categories.slice(1)],
    };

    const diff = diffTaxonomies(before, after);

    expect(diff.languagesAdded).toEqual(['es']);
    expect(diff.categoriesChanged.map((change) => change.parts)).toEqual([
      [{ kind: 'label', language: 'en', before: 'Valuation', after: 'Customs value' }],
    ]);
  });

  it('marks the types a reviewer should look at', () => {
    const after = withType({ ...before, types: [...before.types, findingType('VAL.009')] }, 'VAL.002', (type) => ({
      ...type,
      severity: 'low',
    }));

    expect([...changeMarks(diffTaxonomies(before, after))]).toEqual([
      ['VAL.009', 'added'],
      ['VAL.002', 'changed'],
    ]);
  });
});
