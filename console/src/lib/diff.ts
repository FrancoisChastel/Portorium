import { fieldsChanges, localizedChanges, pair, reordered } from './diffFields';
import {
  type Category,
  type CorrectionMapping,
  type FindingField,
  type FindingType,
  type LocalizedText,
  type Reference,
  type TaxonomyDocument,
} from './taxonomy';

/**
 * What changed between two versions of a taxonomy, computed in the console so that a
 * reviewer sees it before approving (the API stores documents, not differences).
 * Pure: documents in, a description of the change out.
 *
 * - Texts are compared in the languages both versions have, and every change names its
 *   language. A language added or removed is summarised once, not on every type.
 * - Order is reported where it matters: languages (the first is the default), categories and
 *   types (those that moved), and fields and choices within a type.
 * - Codes are unique in a document the API accepted.
 */
export interface TaxonomyDiff {
  readonly languagesAdded: readonly LanguageCoverage[];
  readonly languagesRemoved: readonly LanguageCoverage[];
  /** Set when the languages are in another order, which may change the default. */
  readonly languageOrder: { readonly before: readonly string[]; readonly after: readonly string[] } | null;
  readonly categoriesAdded: readonly Category[];
  readonly categoriesRemoved: readonly Category[];
  readonly categoriesChanged: readonly CategoryChange[];
  readonly categoriesMoved: readonly Move[];
  readonly typesAdded: readonly FindingType[];
  readonly typesRemoved: readonly FindingType[];
  readonly typesChanged: readonly TypeChange[];
  readonly typesMoved: readonly Move[];
}

/** A language and how much of the document it translates. */
export interface LanguageCoverage {
  readonly language: string;
  readonly categories: number;
  readonly types: number;
}

/** An item in another place: positions count from 1. */
export interface Move {
  readonly code: string;
  readonly from: number;
  readonly to: number;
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

export type FieldOption = NonNullable<FindingField['options']>[number];

export type FieldPart =
  | { readonly kind: 'field-added' | 'field-removed'; readonly field: FindingField }
  | {
      readonly kind: 'field-text';
      readonly name: string;
      readonly part: 'label' | 'hint';
      readonly language: string;
      readonly before: string | null;
      readonly after: string | null;
    }
  | { readonly kind: 'field-kind'; readonly name: string; readonly before: string; readonly after: string }
  | { readonly kind: 'field-required'; readonly name: string; readonly before: boolean; readonly after: boolean }
  | { readonly kind: 'option-added' | 'option-removed'; readonly name: string; readonly option: FieldOption }
  | {
      readonly kind: 'option-label';
      readonly name: string;
      readonly value: string;
      readonly language: string;
      readonly before: string | null;
      readonly after: string | null;
    }
  | {
      readonly kind: 'options-order';
      readonly name: string;
      readonly before: readonly string[];
      readonly after: readonly string[];
    }
  | { readonly kind: 'fields-order'; readonly before: readonly string[]; readonly after: readonly string[] };

export type TypePart =
  | TextChange
  | FieldPart
  | { readonly kind: 'category'; readonly before: string; readonly after: string }
  | { readonly kind: 'infraction'; readonly before: boolean; readonly after: boolean }
  | { readonly kind: 'severity'; readonly before: string; readonly after: string }
  | {
      readonly kind: 'keywords';
      readonly language: string;
      readonly added: readonly string[];
      readonly removed: readonly string[];
    }
  | { readonly kind: 'mapping-added' | 'mapping-removed'; readonly mapping: CorrectionMapping }
  | { readonly kind: 'conflicts'; readonly added: readonly string[]; readonly removed: readonly string[] }
  | { readonly kind: 'reference'; readonly before: Reference | null; readonly after: Reference | null };

export function diffTaxonomies(before: TaxonomyDocument, after: TaxonomyDocument): TaxonomyDiff {
  const common = after.languages.filter((language) => before.languages.includes(language));
  const categories = pair(before.categories, after.categories, (item) => item.code);
  const types = pair(before.types, after.types, (item) => item.code);
  return {
    languagesAdded: coverage(after, after.languages.filter((language) => !before.languages.includes(language))),
    languagesRemoved: coverage(before, before.languages.filter((language) => !after.languages.includes(language))),
    languageOrder: sameOrder(before.languages, after.languages)
      ? null
      : { before: before.languages, after: after.languages },
    categoriesAdded: categories.added,
    categoriesRemoved: categories.removed,
    categoriesChanged: categories.kept
      .map(([old, current]) => ({ code: current.code, after: current, parts: categoryParts(old, current, common) }))
      .filter((change) => change.parts.length > 0),
    categoriesMoved: moves(codes(before.categories), codes(after.categories)),
    typesAdded: types.added,
    typesRemoved: types.removed,
    typesChanged: types.kept
      .map(([old, current]) => ({
        code: current.code,
        before: old,
        after: current,
        parts: typeParts(old, current, common),
      }))
      .filter((change) => change.parts.length > 0),
    typesMoved: moves(codes(before.types), codes(after.types)),
  };
}

export function isUnchanged(diff: TaxonomyDiff): boolean {
  const { languageOrder, ...lists } = diff;
  return languageOrder === null && Object.values(lists).every((list: readonly unknown[]) => list.length === 0);
}

/** Codes of the types that a reviewer should look at, and how they changed. */
export function changeMarks(diff: TaxonomyDiff): ReadonlyMap<string, 'added' | 'changed'> {
  return new Map([
    ...diff.typesAdded.map((type) => [type.code, 'added'] as const),
    ...diff.typesChanged.map((change) => [change.code, 'changed'] as const),
  ]);
}

function codes(items: readonly { readonly code: string }[]): string[] {
  return items.map((item) => item.code);
}

function coverage(document: TaxonomyDocument, languages: readonly string[]): LanguageCoverage[] {
  return languages.map((language) => ({
    language,
    categories: document.categories.length,
    types: document.types.length,
  }));
}

/** Whether the languages both versions have come in the same order, with the same default. */
function sameOrder(before: readonly string[], after: readonly string[]): boolean {
  return before[0] === after[0] && !reordered(before, after);
}

/**
 * The items kept in both lists that changed place: those outside the longest run that kept its
 * order. On a tie, the earlier items of `before` are the ones that stay.
 */
export function moves(before: readonly string[], after: readonly string[]): Move[] {
  const a = before.filter((code) => after.includes(code));
  const b = after.filter((code) => before.includes(code));
  const longest = Array.from({ length: a.length + 1 }, () => new Array<number>(b.length + 1).fill(0));
  const at = (i: number, j: number) => longest[i]?.[j] ?? 0;
  for (let i = a.length - 1; i >= 0; i -= 1) {
    for (let j = b.length - 1; j >= 0; j -= 1) {
      longest[i]![j] = a[i] === b[j] ? at(i + 1, j + 1) + 1 : Math.max(at(i + 1, j), at(i, j + 1));
    }
  }
  const stayed = new Set<string>();
  let i = 0;
  let j = 0;
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) {
      stayed.add(a[i]!);
      i += 1;
      j += 1;
    } else if (at(i + 1, j) > at(i, j + 1)) {
      i += 1;
    } else {
      j += 1;
    }
  }
  return b
    .filter((code) => !stayed.has(code))
    .map((code) => ({ code, from: before.indexOf(code) + 1, to: after.indexOf(code) + 1 }));
}

function categoryParts(before: Category, after: Category, languages: readonly string[]): TextChange[] {
  return [
    ...textChanges('label', before.label, after.label, languages),
    ...textChanges('description', before.description, after.description, languages),
  ];
}

function typeParts(before: FindingType, after: FindingType, languages: readonly string[]): TypePart[] {
  return [
    ...textChanges('label', before.label, after.label, languages),
    ...textChanges('description', before.description, after.description, languages),
    ...scalarChanges(before, after),
    ...fieldsChanges(before.fields ?? [], after.fields ?? [], languages),
    ...textChanges('summary', before.summary, after.summary, languages),
    ...keywordChanges(before.keywords ?? {}, after.keywords ?? {}, languages),
    ...mappingChanges(before.correctable_from ?? [], after.correctable_from ?? []),
    ...conflictChanges(before.conflicts ?? [], after.conflicts ?? []),
    ...referenceChanges(before.wco_ref ?? null, after.wco_ref ?? null),
  ];
}

function textChanges(
  kind: TextChange['kind'],
  before: LocalizedText,
  after: LocalizedText,
  languages: readonly string[],
): TextChange[] {
  return localizedChanges(before, after, languages).map((change) => ({ kind, ...change }));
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

function keywordChanges(
  before: Readonly<Record<string, readonly string[]>>,
  after: Readonly<Record<string, readonly string[]>>,
  languages: readonly string[],
): TypePart[] {
  return languages.flatMap((language): TypePart[] => {
    const old = before[language] ?? [];
    const current = after[language] ?? [];
    const added = current.filter((word) => !old.includes(word));
    const removed = old.filter((word) => !current.includes(word));
    return added.length || removed.length ? [{ kind: 'keywords', language, added, removed }] : [];
  });
}

function mappingChanges(before: readonly CorrectionMapping[], after: readonly CorrectionMapping[]): TypePart[] {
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

/** JSON with object keys sorted, so that equal values compare equal whatever their key order. */
export function canonical(value: unknown): string {
  return JSON.stringify(value, (_key, item: unknown) =>
    item && typeof item === 'object' && !Array.isArray(item)
      ? Object.fromEntries(Object.entries(item).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)))
      : item,
  );
}
