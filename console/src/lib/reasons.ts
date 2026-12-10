import type { components } from '../api/schema';
import { formatNumber, isMessageKey, type Lang, type MessageKey } from '../i18n/catalogue';

/**
 * The reasons an officer is given, put in plain words (ADR 0013). Each rule or signal reason is a
 * point to check, numbered in order; the same number marks the parts of the declaration a rule
 * looked at, so nobody has to work out which box a rule was about. A standing is said, not
 * numbered: it names nothing to check on the goods (ADR 0015).
 */
type Schemas = components['schemas'];
/** A reason of what an inspection follows, with the version it came from (`from_version`). */
export type Reason = Schemas['SeenRuleReason'] | Schemas['SeenSignalReason'] | Schemas['SeenStandingReason'];
export type Trigger = Schemas['Trigger'];
export type Point = Schemas['SeenRuleReason'] | Schemas['SeenSignalReason'];

/** A part of the declaration a rule can look at. */
export type Area =
  | 'importer'
  | 'declarant'
  | 'exporter'
  | 'procedure'
  | 'office'
  | 'origin'
  | 'value'
  | 'fob'
  | 'cif'
  | 'weight'
  | 'valuePerKg'
  | 'lines'
  | 'containers'
  | 'mainLineHs'
  | 'lineHs'
  | 'mainLineOrigin'
  | 'lineOrigin'
  | 'mainLineValue'
  | 'lineValue';

/** The features of the rule language (`rules/features.py`) and where they are on the form. */
const AREAS: Readonly<Record<string, readonly Area[]>> = {
  'declaration.office': ['office'],
  'declaration.flow': ['procedure'],
  'declaration.regime_code': ['procedure'],
  'declaration.customs_value': ['value'],
  'declaration.gross_weight_kg': ['weight'],
  'declaration.fob_value': ['fob'],
  'declaration.cif_value': ['cif'],
  'declaration.line_count': ['lines'],
  'declaration.container_count': ['containers'],
  'importer.id': ['importer'],
  'importer.name': ['importer'],
  'importer.age_months': ['importer'],
  'declarant.id': ['declarant'],
  'declarant.name': ['declarant'],
  'exporter.name': ['exporter'],
  'origin.country': ['origin', 'mainLineOrigin'],
  'hs.chapter': ['mainLineHs'],
  'hs.heading': ['mainLineHs'],
  'hs.subheading': ['mainLineHs'],
  'hs.code': ['mainLineHs'],
  'lines.hs_codes': ['lineHs'],
  'lines.hs_chapters': ['lineHs'],
  'lines.origin_countries': ['lineOrigin'],
  'derived.cif_to_fob_ratio': ['fob', 'cif'],
  'derived.value_per_kg': ['valuePerKg'],
  'aggregated.distinct_origins': ['lineOrigin'],
  'aggregated.distinct_hs_chapters': ['lineHs'],
  'aggregated.max_line_value': ['mainLineValue'],
  'aggregated.min_line_value_per_kg': ['lineValue'],
};

export function areasOf(field: string): readonly Area[] {
  return AREAS[field] ?? [];
}

export interface NumberedPoint {
  readonly number: number;
  readonly reason: Point;
}

export interface PointsToCheck {
  readonly points: readonly NumberedPoint[];
  /** The version a standing control stands since, when there is one. */
  readonly standsSince: number | null;
}

export function pointsToCheck(reasons: readonly Reason[]): PointsToCheck {
  const points: NumberedPoint[] = [];
  let standsSince: number | null = null;
  for (const reason of reasons) {
    if (reason.kind === 'standing') {
      standsSince = reason.since_version;
    } else {
      points.push({ number: points.length + 1, reason });
    }
  }
  return { points, standsSince };
}

/**
 * For each part of the declaration shown, the numbers of the points that looked at it, in order.
 * Only the points of the version shown are marked: a point from an earlier version looked at that
 * version's values, which the form shown may no longer hold.
 */
export function marksOf(points: readonly NumberedPoint[], shownVersion: number): ReadonlyMap<Area, readonly number[]> {
  const marks = new Map<Area, number[]>();
  for (const { number, reason } of points) {
    if (reason.kind !== 'rule' || reason.from_version !== shownVersion) {
      continue;
    }
    const areas = new Set(reason.triggers.flatMap((trigger) => areasOf(trigger.field)));
    for (const area of areas) {
      marks.set(area, [...(marks.get(area) ?? []), number]);
    }
  }
  return marks;
}

/** The catalogue key naming a feature in plain words, or null for one the console does not know. */
export function featureKey(field: string): MessageKey | null {
  const key = `feature.${field}`;
  return isMessageKey(key) ? key : null;
}

/** The catalogue key saying what a rule looks for, or null for a comparison it does not know. */
export function expectationKey(op: string): MessageKey | null {
  const key = `looksFor.${op}`;
  return isMessageKey(key) ? key : null;
}

const MAX_DECIMALS = 2;

/** A value as the officer reads it: numbers in their language, lists joined. */
export function valueText(value: Trigger['expected'] | Trigger['actual'], lang: Lang): string {
  if (Array.isArray(value)) {
    return value.map((item) => valueText(item, lang)).join(', ');
  }
  if (typeof value === 'number') {
    const rounded = Math.round(value * 10 ** MAX_DECIMALS) / 10 ** MAX_DECIMALS;
    return formatNumber(lang, rounded);
  }
  return String(value);
}

/** A service's score, between 0 and 1, as a whole number out of 100. */
export function outOf100(score: number): number {
  return Math.round(score * 100);
}

/** The earlier versions points come from, oldest first, when a later version is shown. */
export function earlierVersions(points: readonly NumberedPoint[], shownVersion: number): readonly number[] {
  const versions = new Set(points.map((point) => point.reason.from_version).filter((version) => version < shownVersion));
  return [...versions].sort((a, b) => a - b);
}

const RULE_REFERENCE = 'rule:';

/**
 * The rule a condition refers to, when the condition is that another rule fired or did not
 * (`rules/evaluator.py`: field `rule:<id>`, op `fired` or `not_fired`); otherwise null.
 */
export function ruleReferred(trigger: Trigger): string | null {
  const refers = trigger.op === 'fired' || trigger.op === 'not_fired';
  return refers && trigger.field.startsWith(RULE_REFERENCE) ? trigger.field.slice(RULE_REFERENCE.length) : null;
}
