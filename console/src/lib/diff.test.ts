import { describe, expect, it } from 'vitest';
import { category, field, findingType, taxonomyDocument, text } from '../test/fixtures';
import { canonical, changeMarks, diffTaxonomies, isUnchanged, type TypePart } from './diff';
import type { FindingField, FindingType, TaxonomyDocument } from './taxonomy';

function withType(document: TaxonomyDocument, code: string, change: (type: FindingType) => FindingType): TaxonomyDocument {
  return { ...document, types: document.types.map((type) => (type.code === code ? change(type) : type)) };
}

function withField(document: TaxonomyDocument, name: string, change: (item: FindingField) => FindingField): TaxonomyDocument {
  return withType(document, 'VAL.001', (type) => ({
    ...type,
    fields: (type.fields ?? []).map((item) => (item.name === name ? change(item) : item)),
  }));
}

function partsOf(before: TaxonomyDocument, after: TaxonomyDocument): readonly TypePart[] {
  const [change] = diffTaxonomies(before, after).typesChanged;
  return change?.parts ?? [];
}

/** The same document with a third language, translated everywhere. */
function withSpanish(document: TaxonomyDocument): TaxonomyDocument {
  const add = (localized: Readonly<Record<string, string>>) => ({ ...localized, es: `${localized.en ?? ''} (es)` });
  return {
    ...document,
    languages: [...document.languages, 'es'],
    categories: document.categories.map((item) => ({ ...item, label: add(item.label), description: add(item.description) })),
    types: document.types.map((type) => ({
      ...type,
      label: add(type.label),
      description: add(type.description),
      summary: add(type.summary),
      keywords: { ...type.keywords, es: ['palabra'] },
      fields: (type.fields ?? []).map((item) => ({
        ...item,
        label: add(item.label),
        options: (item.options ?? []).map((option) => ({ ...option, label: add(option.label) })),
      })),
    })),
  };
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

  it('names the language of a reworded type label, with before and after', () => {
    const after = withType(before, 'VAL.001', (type) => ({ ...type, label: text('Undervaluation', 'Minoration de valeur') }));

    expect(partsOf(before, after)).toEqual([
      { kind: 'label', language: 'fr', before: 'Sous-évaluation', after: 'Minoration de valeur' },
    ]);
  });

  it('names the language of a reworded field label, hint and choice', () => {
    const withHint = withField(before, 'declared_value', (item) => ({ ...item, hint: text('From the line.', 'Reprise de l’article.') }));
    let after = withField(withHint, 'declared_value', (item) => ({
      ...item,
      label: text('Declared value', 'Valeur déclarée par le déclarant'),
      hint: text('From the line, as declared.', 'Reprise de l’article.'),
    }));
    after = withType(after, 'VAL.001', (type) => ({
      ...type,
      fields: [
        ...(type.fields ?? []),
        field('basis', { type: 'enum', label: text('Basis', 'Fondement'), options: [{ value: 'a1', label: text('Article 1', 'Article premier') }] }),
      ],
    }));
    const base = withType(withHint, 'VAL.001', (type) => ({
      ...type,
      fields: [
        ...(type.fields ?? []),
        field('basis', { type: 'enum', label: text('Basis', 'Fondement'), options: [{ value: 'a1', label: text('Article 1', 'Article 1') }] }),
      ],
    }));

    expect(partsOf(base, after)).toEqual([
      { kind: 'field-text', name: 'declared_value', part: 'label', language: 'fr', before: 'Valeur déclarée', after: 'Valeur déclarée par le déclarant' },
      { kind: 'field-text', name: 'declared_value', part: 'hint', language: 'en', before: 'From the line.', after: 'From the line, as declared.' },
      { kind: 'option-label', name: 'basis', value: 'a1', language: 'fr', before: 'Article 1', after: 'Article premier' },
    ]);
  });

  it('reports a keyword added in one language', () => {
    const after = withType(before, 'VAL.001', (type) => ({
      ...type,
      keywords: { ...type.keywords, en: [...(type.keywords?.en ?? []), 'under-invoicing'] },
    }));

    expect(partsOf(before, after)).toEqual([{ kind: 'keywords', language: 'en', added: ['under-invoicing'], removed: [] }]);
  });

  it('reports a renamed field as one removed and one added, and kind and entry changes', () => {
    const after = withType(before, 'VAL.001', (type) => ({
      ...type,
      fields: (type.fields ?? []).map((item) => {
        if (item.name === 'comment') {
          return { ...item, name: 'remarks' };
        }
        return item.name === 'found_value' ? { ...item, type: 'number', required: false } : item;
      }),
    }));

    expect(partsOf(before, after).map((part) => part.kind)).toEqual([
      'field-kind',
      'field-required',
      'field-added',
      'field-removed',
    ]);
  });

  it('reports choices added, removed and reordered', () => {
    const options = [
      { value: 'pcs', label: text('pieces', 'pièces') },
      { value: 'kg', label: text('kg', 'kg') },
      { value: 'l', label: text('litres', 'litres') },
    ];
    const base = withType(before, 'QTY.003', (type) => ({
      ...type,
      fields: (type.fields ?? []).map((item) => (item.name === 'unit' ? { ...item, options } : item)),
    }));
    const after = withType(base, 'QTY.003', (type) => ({
      ...type,
      fields: (type.fields ?? []).map((item) =>
        item.name === 'unit' ? { ...item, options: [options[1]!, options[0]!, { value: 'm', label: text('metres', 'mètres') }] } : item,
      ),
    }));

    const [change] = diffTaxonomies(base, after).typesChanged;

    expect(change?.parts).toEqual([
      { kind: 'option-added', name: 'unit', option: { value: 'm', label: text('metres', 'mètres') } },
      { kind: 'option-removed', name: 'unit', option: options[2] },
      { kind: 'options-order', name: 'unit', before: ['pcs', 'kg', 'l'], after: ['kg', 'pcs', 'm'] },
    ]);
  });

  it('reports fields put in another order', () => {
    const after = withType(before, 'VAL.001', (type) => ({ ...type, fields: [...(type.fields ?? [])].reverse() }));

    expect(partsOf(before, after)).toEqual([
      {
        kind: 'fields-order',
        before: ['line_no', 'declared_value', 'found_value', 'comment'],
        after: ['comment', 'found_value', 'declared_value', 'line_no'],
      },
    ]);
  });

  it('reports types and categories moved, without calling them changed', () => {
    const [first, second, third] = before.types;
    const after = { ...before, types: [third!, first!, second!], categories: [...before.categories].reverse() };

    const diff = diffTaxonomies(before, after);

    expect(diff.typesMoved).toEqual([{ code: 'QTY.003', from: 3, to: 1 }]);
    expect(diff.categoriesMoved).toEqual([{ code: 'QTY', from: 2, to: 1 }]);
    expect(diff.typesChanged).toEqual([]);
    expect(isUnchanged(diff)).toBe(false);
  });

  it('reports the order of languages, the first being the default', () => {
    const after = { ...before, languages: ['fr', 'en'] };

    const diff = diffTaxonomies(before, after);

    expect(diff.languageOrder).toEqual({ before: ['en', 'fr'], after: ['fr', 'en'] });
    expect(diff.typesChanged).toEqual([]);
  });

  it('summarises a language added once, instead of marking every type as changed', () => {
    const diff = diffTaxonomies(before, withSpanish(before));

    expect(diff.languagesAdded).toEqual([{ language: 'es', categories: 2, types: 3 }]);
    expect(diff.typesChanged).toEqual([]);
    expect(diff.categoriesChanged).toEqual([]);
    expect(diff.languageOrder).toBeNull();
  });

  it('summarises a language removed once', () => {
    const diff = diffTaxonomies(withSpanish(before), before);

    expect(diff.languagesRemoved).toEqual([{ language: 'es', categories: 2, types: 3 }]);
    expect(diff.typesChanged).toEqual([]);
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

    expect(partsOf(before, after).map((part) => part.kind)).toEqual([
      'severity',
      'summary',
      'mapping-removed',
      'conflicts',
      'reference',
    ]);
  });

  it('reports a category relabelled, with its language', () => {
    const after = { ...before, categories: [category('VAL', { label: text('Customs value', 'Valeur en douane') }), ...before.categories.slice(1)] };

    expect(diffTaxonomies(before, after).categoriesChanged.map((change) => change.parts)).toEqual([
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
