import {
  fieldsOf,
  type Category,
  type CorrectionMapping,
  type FindingField,
  type FindingType,
  type LocalizedText,
  type Reference,
  type Severity,
  type TaxonomyDocument,
} from './taxonomy';

/**
 * What changed between two versions of a taxonomy, computed in the console so that a
 * reviewer sees it before approving (the API stores documents, not differences).
 * Pure: documents in, a description of the change out.
 *
 * Content is compared, not order: categories, types, fields and keywords are matched by their
 * code, name or text, so moving them around is not a change. Codes are unique in a document
 * the API accepted.
 */
export interface TaxonomyDiff {
  readonly languagesAdded: readonly string[];
  readonly languagesRemoved: readonly string[];
  readonly categoriesAdded: readonly Category[];
  readonly categoriesRemoved: readonly Category[];
  readonly categoriesChanged: readonly CategoryChange[];
  readonly typesAdded: readonly FindingType[];
  readonly typesRemoved: readonly FindingType[];
  readonly typesChanged: readonly TypeChange[];
}

export interface CategoryChange {
  readonly code: string;
  readonly after: Category;
  readonly parts: readonly TextChange[];
}

export interface TypeChange {
  readonly code: string;
  readonly before: FindingType;
  readonly after: FindingType;
  readonly parts: readonly TypePart[];
}

export interface TextChange {
  readonly kind: 'label' | 'description' | 'summary';
  readonly language: string;
  readonly before: string | null;
  readonly after: string | null;
}

export type TypePart =
  | TextChange
  | { readonly kind: 'category'; readonly before: string; readonly after: string }
  | { readonly kind: 'infraction'; readonly before: boolean; readonly after: boolean }
  | { readonly kind: 'severity'; readonly before: Severity; readonly after: Severity }
  | { readonly kind: 'field-added'; readonly field: FindingField }
  | { readonly kind: 'field-removed'; readonly field: FindingField }
  | {
      readonly kind: 'field-changed';
      readonly before: FindingField;
      readonly after: FindingField;
    }
  | {
      readonly kind: 'keywords';
      readonly language: string;
      readonly added: readonly string[];
      readonly removed: readonly string[];
    }
  | { readonly kind: 'mapping-added'; readonly mapping: CorrectionMapping }
  | { readonly kind: 'mapping-removed'; readonly mapping: CorrectionMapping }
  | {
      readonly kind: 'conflicts';
      readonly added: readonly string[];
      readonly removed: readonly string[];
    }
  | {
      readonly kind: 'reference';
      readonly before: Reference | null;
      readonly after: Reference | null;
    };

export function diffTaxonomies(before: TaxonomyDocument, after: TaxonomyDocument): TaxonomyDiff {
  const categories = pair(before.categories, after.categories);
  const types = pair(before.types, after.types);
  return {
    languagesAdded: after.languages.filter((code) => !before.languages.includes(code)),
    languagesRemoved: before.languages.filter((code) => !after.languages.includes(code)),
    categoriesAdded: categories.added,
    categoriesRemoved: categories.removed,
    categoriesChanged: categories.kept
      .map(([old, current]) => ({ code: current.code, after: current, parts: categoryParts(old, current) }))
      .filter((change) => change.parts.length > 0),
    typesAdded: types.added,
    typesRemoved: types.removed,
    typesChanged: types.kept
      .map(([old, current]) => ({ code: current.code, before: old, after: current, parts: typeParts(old, current) }))
      .filter((change) => change.parts.length > 0),
  };
}

export function isUnchanged(diff: TaxonomyDiff): boolean {
  return Object.values(diff).every((list: readonly unknown[]) => list.length === 0);
}

/** Codes of the types that a reviewer should look at, and how they changed. */
export function changeMarks(diff: TaxonomyDiff): ReadonlyMap<string, 'added' | 'changed'> {
  return new Map([
    ...diff.typesAdded.map((type) => [type.code, 'added'] as const),
    ...diff.typesChanged.map((change) => [change.code, 'changed'] as const),
  ]);
}

interface Coded {
  readonly code: string;
}

function pair<T extends Coded>(before: readonly T[], after: readonly T[]) {
  const old = new Map(before.map((item) => [item.code, item]));
  const current = new Set(after.map((item) => item.code));
  return {
    added: after.filter((item) => !old.has(item.code)),
    removed: before.filter((item) => !current.has(item.code)),
    kept: after.flatMap((item): [T, T][] => {
      const previous = old.get(item.code);
      return previous ? [[previous, item]] : [];
    }),
  };
}

function categoryParts(before: Category, after: Category): TextChange[] {
  return [
    ...textChanges('label', before.label, after.label),
    ...textChanges('description', before.description, after.description),
  ];
}

function typeParts(before: FindingType, after: FindingType): TypePart[] {
  return [
    ...textChanges('label', before.label, after.label),
    ...textChanges('description', before.description, after.description),
    ...scalarChanges(before, after),
    ...fieldChanges(fieldsOf(before), fieldsOf(after)),
    ...textChanges('summary', before.summary, after.summary),
    ...keywordChanges(before.keywords ?? {}, after.keywords ?? {}),
    ...mappingChanges(before.correctable_from ?? [], after.correctable_from ?? []),
    ...conflictChanges(before.conflicts ?? [], after.conflicts ?? []),
    ...referenceChanges(before.wco_ref ?? null, after.wco_ref ?? null),
  ];
}

function textChanges(kind: TextChange['kind'], before: LocalizedText, after: LocalizedText): TextChange[] {
  const languages = unique([...Object.keys(before), ...Object.keys(after)]);
  return languages
    .filter((language) => before[language] !== after[language])
    .map((language) => ({ kind, language, before: before[language] ?? null, after: after[language] ?? null }));
}

function scalarChanges(before: FindingType, after: FindingType): TypePart[] {
  const parts: TypePart[] = [];
  if (before.category !== after.category) {
    parts.push({ kind: 'category', before: before.category, after: after.category });
  }
  if (before.infraction !== after.infraction) {
    parts.push({ kind: 'infraction', before: before.infraction, after: after.infraction });
  }
  if (before.severity !== after.severity) {
    parts.push({ kind: 'severity', before: before.severity, after: after.severity });
  }
  return parts;
}

function fieldChanges(before: readonly FindingField[], after: readonly FindingField[]): TypePart[] {
  const old = new Map(before.map((field) => [field.name, field]));
  const current = new Set(after.map((field) => field.name));
  return [
    ...after.flatMap((field): TypePart[] => {
      const previous = old.get(field.name);
      if (!previous) {
        return [{ kind: 'field-added', field }];
      }
      return canonical(previous) === canonical(field)
        ? []
        : [{ kind: 'field-changed', before: previous, after: field }];
    }),
    ...before
      .filter((field) => !current.has(field.name))
      .map((field): TypePart => ({ kind: 'field-removed', field })),
  ];
}

function keywordChanges(
  before: Readonly<Record<string, readonly string[]>>,
  after: Readonly<Record<string, readonly string[]>>,
): TypePart[] {
  const languages = unique([...Object.keys(before), ...Object.keys(after)]);
  return languages.flatMap((language): TypePart[] => {
    const old = before[language] ?? [];
    const current = after[language] ?? [];
    const added = current.filter((word) => !old.includes(word));
    const removed = old.filter((word) => !current.includes(word));
    return added.length || removed.length ? [{ kind: 'keywords', language, added, removed }] : [];
  });
}

function mappingChanges(
  before: readonly CorrectionMapping[],
  after: readonly CorrectionMapping[],
): TypePart[] {
  const old = new Set(before.map(canonical));
  const current = new Set(after.map(canonical));
  return [
    ...after
      .filter((mapping) => !old.has(canonical(mapping)))
      .map((mapping): TypePart => ({ kind: 'mapping-added', mapping })),
    ...before
      .filter((mapping) => !current.has(canonical(mapping)))
      .map((mapping): TypePart => ({ kind: 'mapping-removed', mapping })),
  ];
}

function conflictChanges(before: readonly string[], after: readonly string[]): TypePart[] {
  const added = after.filter((code) => !before.includes(code));
  const removed = before.filter((code) => !after.includes(code));
  return added.length || removed.length ? [{ kind: 'conflicts', added, removed }] : [];
}

function referenceChanges(before: Reference | null, after: Reference | null): TypePart[] {
  return canonical(before) === canonical(after) ? [] : [{ kind: 'reference', before, after }];
}

function unique(values: readonly string[]): string[] {
  return [...new Set(values)];
}

/** JSON with object keys sorted, so that equal values compare equal whatever their key order. */
export function canonical(value: unknown): string {
  return JSON.stringify(value, (_key, item: unknown) =>
    item && typeof item === 'object' && !Array.isArray(item)
      ? Object.fromEntries(Object.entries(item).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)))
      : item,
  );
}
