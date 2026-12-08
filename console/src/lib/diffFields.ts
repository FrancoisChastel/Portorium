import type { FieldOption, FieldPart } from './diff';
import type { FindingField, LocalizedText } from './taxonomy';

/** How a field changed between two versions of a type. Pure; used by `diff.ts`. */

export interface LocalizedChange {
  readonly language: string;
  readonly before: string | null;
  readonly after: string | null;
}

/** The languages in which a text differs, among those both versions have. */
export function localizedChanges(
  before: LocalizedText | null | undefined,
  after: LocalizedText | null | undefined,
  languages: readonly string[],
): LocalizedChange[] {
  return languages
    .map((language) => ({ language, before: before?.[language] ?? null, after: after?.[language] ?? null }))
    .filter((change) => change.before !== change.after);
}

/** Items matched by key: added, removed, and the pairs kept in both. */
export function pair<T>(before: readonly T[], after: readonly T[], keyOf: (item: T) => string) {
  const old = new Map(before.map((item) => [keyOf(item), item]));
  const current = new Set(after.map(keyOf));
  return {
    added: after.filter((item) => !old.has(keyOf(item))),
    removed: before.filter((item) => !current.has(keyOf(item))),
    kept: after.flatMap((item): [T, T][] => {
      const previous = old.get(keyOf(item));
      return previous === undefined ? [] : [[previous, item]];
    }),
  };
}

/** Whether the items both lists have come in another order. */
export function reordered(before: readonly string[], after: readonly string[]): boolean {
  const kept = (list: readonly string[], other: readonly string[]) => list.filter((item) => other.includes(item));
  return kept(before, after).join('\u0000') !== kept(after, before).join('\u0000');
}

/** Fields in the order of the new version: changed or added; then removed; then their order. */
export function fieldsChanges(
  before: readonly FindingField[],
  after: readonly FindingField[],
  languages: readonly string[],
): FieldPart[] {
  const old = new Map(before.map((field) => [field.name, field]));
  const current = new Set(after.map((field) => field.name));
  const names = (fields: readonly FindingField[]) => fields.map((field) => field.name);
  return [
    ...after.flatMap((field): FieldPart[] => {
      const previous = old.get(field.name);
      return previous ? fieldChanges(previous, field, languages) : [{ kind: 'field-added', field }];
    }),
    ...before.filter((field) => !current.has(field.name)).map((field): FieldPart => ({ kind: 'field-removed', field })),
    ...(reordered(names(before), names(after))
      ? [{ kind: 'fields-order', before: names(before), after: names(after) } as const]
      : []),
  ];
}

function fieldChanges(before: FindingField, after: FindingField, languages: readonly string[]): FieldPart[] {
  const name = after.name;
  const texts = (part: 'label' | 'hint', old: LocalizedText | null | undefined, now: LocalizedText | null | undefined) =>
    localizedChanges(old, now, languages).map((change): FieldPart => ({ kind: 'field-text', name, part, ...change }));
  const parts: FieldPart[] = [...texts('label', before.label, after.label), ...texts('hint', before.hint, after.hint)];
  if (before.type !== after.type) {
    parts.push({ kind: 'field-kind', name, before: before.type, after: after.type });
  }
  if (before.required !== after.required) {
    parts.push({ kind: 'field-required', name, before: before.required, after: after.required });
  }
  return [...parts, ...optionChanges(name, before.options ?? [], after.options ?? [], languages)];
}

function optionChanges(
  name: string,
  before: readonly FieldOption[],
  after: readonly FieldOption[],
  languages: readonly string[],
): FieldPart[] {
  const { added, removed, kept } = pair(before, after, (option) => option.value);
  const values = (options: readonly FieldOption[]) => options.map((option) => option.value);
  return [
    ...added.map((option): FieldPart => ({ kind: 'option-added', name, option })),
    ...removed.map((option): FieldPart => ({ kind: 'option-removed', name, option })),
    ...kept.flatMap(([old, now]) =>
      localizedChanges(old.label, now.label, languages).map(
        (change): FieldPart => ({ kind: 'option-label', name, value: now.value, ...change }),
      ),
    ),
    ...(reordered(values(before), values(after))
      ? [{ kind: 'options-order', name, before: values(before), after: values(after) } as const]
      : []),
  ];
}
