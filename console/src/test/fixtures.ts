import example from '../../../examples/taxonomy/findings-v1.json';
import type {
  Category,
  FindingField,
  FindingType,
  TaxonomyDocument,
  TaxonomySummary,
  TaxonomyVersion,
} from '../lib/taxonomy';

/** Builders for test data, after tests/factories.py: every argument has a sensible default. */

export const EXAMPLE = example as unknown as TaxonomyDocument;

export function text(en: string, fr: string): Readonly<Record<string, string>> {
  return { en, fr };
}

export function field(name = 'comment', overrides: Partial<FindingField> = {}): FindingField {
  return { name, type: 'text', required: false, label: text('Comment', 'Commentaire'), options: [], ...overrides };
}

export function findingType(code = 'VAL.001', overrides: Partial<FindingType> = {}): FindingType {
  return {
    code,
    category: code.split('.')[0] ?? 'VAL',
    label: text('Undervaluation', 'Sous-évaluation'),
    description: text('The declared value is below the value found.', 'La valeur déclarée est inférieure à la valeur constatée.'),
    infraction: true,
    severity: 'high',
    fields: [
      field('line_no', { type: 'line', required: true, label: text('Affected line', 'Article concerné') }),
      field('declared_value', { type: 'amount', required: true, label: text('Declared value', 'Valeur déclarée') }),
      field('found_value', { type: 'amount', required: true, label: text('Value found', 'Valeur constatée') }),
      field(),
    ],
    conflicts: [],
    summary: text(
      'Line {line_no}: {declared_value} declared, {found_value} found',
      'Article {line_no} : valeur déclarée {declared_value}, valeur constatée {found_value}',
    ),
    keywords: { en: ['undervaluation', 'low price'], fr: ['sous-évaluation', 'minoration de valeur'] },
    correctable_from: [
      {
        field: 'line.customs_value',
        direction: 'increase',
        prefill: { line_no: '$line_no', declared_value: '$declared', found_value: '$found' },
      },
    ],
    wco_ref: { text: 'WTO Valuation Agreement, Article 1', verified: false },
    ...overrides,
  };
}

export function category(code = 'VAL', overrides: Partial<Category> = {}): Category {
  return {
    code,
    label: code === 'VAL' ? text('Valuation', 'Valeur en douane') : text(`Category ${code}`, `Catégorie ${code}`),
    description: text(`Findings of kind ${code}.`, `Constatations de type ${code}.`),
    ...overrides,
  };
}

/** Two categories and three types: an undervaluation and an overvaluation that conflict, and undeclared goods. */
export function taxonomyDocument(overrides: Partial<TaxonomyDocument> = {}): TaxonomyDocument {
  return {
    languages: ['en', 'fr'],
    categories: [category('VAL'), category('QTY', { label: text('Quantity', 'Quantité') })],
    types: [
      findingType('VAL.001', { conflicts: ['VAL.002'] }),
      findingType('VAL.002', {
        label: text('Overvaluation', 'Surévaluation'),
        severity: 'medium',
        conflicts: ['VAL.001'],
        keywords: { en: ['overvaluation'], fr: ['surévaluation'] },
        correctable_from: [
          { field: 'line.customs_value', direction: 'decrease', prefill: { line_no: '$line_no', declared_value: '$declared' } },
        ],
      }),
      findingType('QTY.003', {
        label: text('Undeclared goods', 'Marchandises non déclarées'),
        infraction: true,
        severity: 'medium',
        fields: [
          field('line_no', { type: 'line', required: false, label: text('Line', 'Article') }),
          field('unit', {
            type: 'enum',
            required: true,
            label: text('Unit', 'Unité'),
            options: [
              { value: 'pcs', label: text('pieces', 'pièces') },
              { value: 'kg', label: text('kg', 'kg') },
            ],
          }),
        ],
        summary: text('{unit} undeclared', '{unit} non déclarés'),
        keywords: { en: ['concealment'], fr: ['dissimulation', 'œuvre'] },
        correctable_from: [{ field: 'line.added', direction: 'any', prefill: { line_no: '$line_no' } }],
        wco_ref: null,
      }),
    ],
    ...overrides,
  };
}

export const SHA = '3f2a9c1e7b4d00112233445566778899aabbccddeeff00112233445566778899';

export function version(overrides: Partial<TaxonomyVersion> = {}): TaxonomyVersion {
  return {
    version: 1,
    document: taxonomyDocument() as unknown as TaxonomyVersion['document'],
    status: 'active',
    created_by: 'admin-a',
    created_at: '2026-12-08T09:00:00Z',
    reviewed_by: 'admin-b',
    reviewed_at: '2026-12-08T10:30:00Z',
    review_comment: null,
    ...overrides,
  };
}

export function summary(overrides: Partial<TaxonomySummary> = {}): TaxonomySummary {
  return {
    version: 1,
    status: 'active',
    created_by: 'admin-a',
    created_at: '2026-12-08T09:00:00Z',
    reviewed_by: 'admin-b',
    reviewed_at: '2026-12-08T10:30:00Z',
    review_comment: null,
    document_sha256: SHA,
    category_count: 2,
    type_count: 3,
    ...overrides,
  };
}
