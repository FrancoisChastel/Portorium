import type { components } from '../api/schema';
import { asTaxonomyDocument } from './taxonomyGuard';

/** The taxonomy document, typed from the API's own description of it. */
export type TaxonomyDocument = components['schemas']['TaxonomyDocument'];
export type Category = components['schemas']['Category'];
export type FindingType = components['schemas']['FindingType'];
export type FindingField = components['schemas']['FindingField'];
export type CorrectionMapping = components['schemas']['CorrectionMapping'];
export type Reference = components['schemas']['Reference'];
export type TaxonomyVersion = components['schemas']['TaxonomyVersionOut'];
export type TaxonomySummary = components['schemas']['TaxonomySummaryOut'];
export type LocalizedText = Readonly<Record<string, string>>;
export type Severity = FindingType['severity'];
export type FieldType = FindingField['type'];
export type CorrectablePath = CorrectionMapping['field'];
export type PrefillSource = CorrectionMapping['prefill'] extends
  | Readonly<Record<string, infer Source>>
  | undefined
  ? Source
  : never;

export type VersionStatus = 'draft' | 'active' | 'superseded' | 'rejected';

/** The version's document, or null when it does not have the shape the console can show. */
export function documentOf(version: TaxonomyVersion): TaxonomyDocument | null {
  return asTaxonomyDocument(version.document);
}

export function statusOf(value: string): VersionStatus {
  return value === 'active' || value === 'superseded' || value === 'rejected' ? value : 'draft';
}

/**
 * The language taxonomy content is shown in: the console's language when the document has
 * it, otherwise the document's first language.
 */
export function contentLanguage(document: TaxonomyDocument, lang: string): string {
  return document.languages.includes(lang) ? lang : (document.languages[0] ?? lang);
}

/** A localized text in `language`, falling back to any text it has. */
export function textIn(text: LocalizedText | null | undefined, language: string): string {
  if (!text) {
    return '';
  }
  return text[language] ?? Object.values(text)[0] ?? '';
}

export function fieldsOf(type: FindingType): readonly FindingField[] {
  return type.fields ?? [];
}

/** A line-level type records the line it is about, in its `line_no` field. */
export function isLineLevel(type: FindingType): boolean {
  return fieldsOf(type).some((field) => field.type === 'line');
}

export function typesIn(document: TaxonomyDocument, category: string | null): readonly FindingType[] {
  return category === null ? document.types : document.types.filter((type) => type.category === category);
}

export function countByCategory(types: readonly FindingType[]): ReadonlyMap<string, number> {
  const counts = new Map<string, number>();
  for (const type of types) {
    counts.set(type.category, (counts.get(type.category) ?? 0) + 1);
  }
  return counts;
}

export type SummaryPart =
  | { readonly kind: 'text'; readonly text: string }
  | { readonly kind: 'placeholder'; readonly name: string };

/** A summary template split into its words and its `{field}` placeholders. */
export function summaryParts(template: string): readonly SummaryPart[] {
  const parts: SummaryPart[] = [];
  let last = 0;
  for (const match of template.matchAll(/\{([a-z][a-z0-9_]*)\}/g)) {
    if (match.index > last) {
      parts.push({ kind: 'text', text: template.slice(last, match.index) });
    }
    parts.push({ kind: 'placeholder', name: match[1] ?? '' });
    last = match.index + match[0].length;
  }
  if (last < template.length) {
    parts.push({ kind: 'text', text: template.slice(last) });
  }
  return parts;
}

/** The first characters of a SHA-256, enough to tell documents apart at a glance. */
export function shortFingerprint(sha256: string): string {
  return sha256.slice(0, 12);
}
