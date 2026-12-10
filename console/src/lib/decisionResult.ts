import { has, isList, isRecord, isString, optional } from './guards';

/**
 * How a decision was reached, as the full view stores it (`DecisionResult` in
 * `decisions/engine.py`). Only analysts and auditors read it; an officer's screen never does
 * (ADR 0013).
 */
export interface Outcome {
  readonly channel: string;
  readonly control_type: string;
}

export interface RuleHit {
  readonly rule_id: string;
  readonly version: number;
  readonly title: string;
  readonly channel: string;
  readonly control_type: string;
  readonly mandatory: boolean;
}

export interface DecisionResult {
  readonly outcome: Outcome;
  readonly baseline: Outcome;
  readonly basis: { readonly layer: string; readonly rule_ids: readonly string[]; readonly signals: readonly string[] };
  readonly random: { readonly selected: boolean; readonly seed_id: string; readonly segment: string; readonly rate: number; readonly draw: number };
  readonly rule_hits: readonly RuleHit[];
  readonly signals: Readonly<Record<string, number>>;
  readonly warnings: readonly string[];
  readonly unheld?: Outcome;
  readonly standing?: { readonly since_version: number; readonly channel: string; readonly control_type: string };
}

export interface PluginCall {
  readonly plugin_id: string;
  readonly plugin_version: string;
  readonly status: string;
  readonly model_version?: string | null;
}

const isNumber = (value: unknown): boolean => typeof value === 'number' && Number.isFinite(value);
const isBoolean = (value: unknown): boolean => typeof value === 'boolean';
const isOutcome = (value: unknown): boolean => has(value, { channel: isString, control_type: isString });
const isHit = (value: unknown): boolean =>
  has(value, { rule_id: isString, version: isNumber, title: isString, channel: isString, control_type: isString, mandatory: isBoolean });

export function resultOf(value: unknown): DecisionResult | null {
  const valid = has(value, {
    outcome: isOutcome,
    baseline: isOutcome,
    basis: (item) =>
      has(item, { layer: isString, rule_ids: (ids) => isList(ids, isString), signals: (names) => isList(names, isString) }),
    random: (item) => has(item, { selected: isBoolean, seed_id: isString, segment: isString, rate: isNumber, draw: isNumber }),
    rule_hits: (item) => isList(item, isHit),
    signals: (item) => isRecord(item) && Object.values(item).every(isNumber),
    warnings: (item) => isList(item, isString),
    unheld: optional(isOutcome),
    standing: optional((item) => has(item, { since_version: isNumber, channel: isString, control_type: isString })),
  });
  return valid ? (value as DecisionResult) : null;
}

export function callsOf(value: unknown): readonly PluginCall[] {
  const isCall = (item: unknown) => has(item, { plugin_id: isString, plugin_version: isString, status: isString });
  return isList(value, isCall) ? (value as PluginCall[]) : [];
}
