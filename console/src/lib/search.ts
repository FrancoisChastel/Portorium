import { textIn, type FindingType } from './taxonomy';

const LIGATURES: Readonly<Record<string, string>> = { œ: 'oe', æ: 'ae', ß: 'ss' };

/**
 * Text folded for searching: lower case, without accents or ligatures, with one kind of
 * apostrophe and single spaces. "Sous-Évaluation" and "sous-evaluation" fold the same.
 */
export function fold(text: string): string {
  return text
    .normalize('NFD')
    .replace(/\p{M}/gu, '')
    .toLowerCase()
    .replace(/[œæß]/g, (letter) => LIGATURES[letter] ?? letter)
    .replace(/[’ʼ`´]/g, "'")
    .replace(/\s+/g, ' ')
    .trim();
}

/** Everything a type can be found by in `language`: its code, its label and its keywords. */
function searchableText(type: FindingType, language: string): string {
  const keywords = type.keywords?.[language] ?? [];
  return fold([type.code, textIn(type.label, language), ...keywords].join(' '));
}

/** Whether every word of `query` appears in the type's code, label or keywords. */
export function matchesQuery(type: FindingType, query: string, language: string): boolean {
  const words = fold(query).split(' ').filter(Boolean);
  if (words.length === 0) {
    return true;
  }
  const text = searchableText(type, language);
  return words.every((word) => text.includes(word));
}

export function searchTypes(
  types: readonly FindingType[],
  query: string,
  language: string,
): readonly FindingType[] {
  return types.filter((type) => matchesQuery(type, query, language));
}
