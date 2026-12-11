import { has, isList, isRecord, isString, isText, optional } from './guards';
import type { TaxonomyDocument } from './taxonomy';

/**
 * A structural check of a taxonomy document received from the API, before anything renders
 * it. It checks shapes, not values: a field type, a correction path or a severity the console
 * does not know yet passes, and the screens show it as it is.
 */
export function asTaxonomyDocument(value: unknown): TaxonomyDocument | null {
  if (!isRecord(value)) {
    return null;
  }
  const { languages, categories, types } = value;
  const valid =
    isList(languages, isString) &&
    languages.length > 0 &&
    isList(categories, isCategory) &&
    isList(types, isFindingType);
  return valid ? (value as unknown as TaxonomyDocument) : null;
}

function isCategory(value: unknown): boolean {
  return has(value, { code: isString, label: isText, description: isText });
}

function isOption(value: unknown): boolean {
  return has(value, { value: isString, label: isText });
}

function isField(value: unknown): boolean {
  return has(value, {
    name: isString,
    type: isString,
    required: (item) => typeof item === 'boolean',
    label: isText,
    hint: optional(isText),
    options: optional((item) => isList(item, isOption)),
  });
}

function isMapping(value: unknown): boolean {
  return has(value, { field: isString, direction: isString, prefill: optional(isText) });
}

function isFindingType(value: unknown): boolean {
  return has(value, {
    code: isString,
    category: isString,
    label: isText,
    description: isText,
    infraction: (item) => typeof item === 'boolean',
    severity: isString,
    summary: isText,
    fields: optional((item) => isList(item, isField)),
    conflicts: optional((item) => isList(item, isString)),
    keywords: optional((item) => isRecord(item) && Object.values(item).every((words) => isList(words, isString))),
    correctable_from: optional((item) => isList(item, isMapping)),
    wco_ref: optional((item) => has(item, { text: isString, verified: (flag) => typeof flag === 'boolean' })),
  });
}
