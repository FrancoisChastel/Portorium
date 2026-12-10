import { has, isList, isRecord, isString, optional } from './guards';

/**
 * A declaration version as the API stores it (the canonical model, `declarations/models.py`).
 * Amounts arrive as decimal strings and stay strings until they are formatted, so nothing is
 * rounded on the way. A snapshot stored before documents existed has no `documents`.
 */
export interface Party {
  readonly name: string;
  readonly id?: string | null;
  readonly registered_on?: string | null;
}

export interface Line {
  readonly line_no: number;
  readonly hs_code: string;
  readonly description: string;
  readonly customs_value: string;
  readonly gross_weight_kg: string;
  readonly origin_country?: string | null;
  readonly quantity?: string | null;
  readonly unit?: string | null;
}

export interface DeclarationDocument {
  readonly kind: string;
  readonly number: string;
  readonly date?: string | null;
  readonly issuer?: string | null;
  readonly reference?: string | null;
}

export interface Snapshot {
  readonly declaration_id: string;
  readonly version: number;
  readonly office: string;
  readonly flow: string;
  readonly regime_code?: string | null;
  readonly registered_at: string;
  readonly importer: Party;
  readonly declarant?: Party | null;
  readonly exporter?: Party | null;
  readonly origin_country?: string | null;
  readonly currency: string;
  readonly fob_value?: string | null;
  readonly cif_value?: string | null;
  readonly container_ids?: readonly string[];
  readonly line_items: readonly Line[];
  readonly documents?: readonly DeclarationDocument[];
}

const isNumber = (value: unknown): boolean => typeof value === 'number' && Number.isFinite(value);
const isParty = (value: unknown): boolean =>
  has(value, { name: isString, id: optional(isString), registered_on: optional(isString) });
const isLine = (value: unknown): boolean =>
  has(value, {
    line_no: isNumber,
    hs_code: isString,
    description: isString,
    customs_value: isString,
    gross_weight_kg: isString,
    origin_country: optional(isString),
    quantity: optional(isString),
    unit: optional(isString),
  });
const isDocument = (value: unknown): boolean =>
  has(value, { kind: isString, number: isString, date: optional(isString), issuer: optional(isString) });

/** The snapshot, or null when it does not have the shape the console reads. */
export function snapshotOf(value: unknown): Snapshot | null {
  const valid =
    isRecord(value) &&
    has(value, {
      declaration_id: isString,
      version: isNumber,
      office: isString,
      flow: isString,
      regime_code: optional(isString),
      registered_at: isString,
      importer: isParty,
      declarant: optional(isParty),
      exporter: optional(isParty),
      origin_country: optional(isString),
      currency: isString,
      fob_value: optional(isString),
      cif_value: optional(isString),
      container_ids: optional((item) => isList(item, isString)),
      line_items: (item) => isList(item, isLine) && item.length > 0,
      documents: optional((item) => isList(item, isDocument)),
    });
  return valid ? (value as unknown as Snapshot) : null;
}

const SCALE = 4;
const PLAIN_DECIMAL = /^(\d+)(?:\.(\d{1,4}))?$/;

/** A decimal string in ten-thousandths, the precision of the canonical model. */
function toUnits(amount: string): bigint {
  const match = PLAIN_DECIMAL.exec(amount);
  if (match) {
    return BigInt(match[1] ?? '0') * 10n ** BigInt(SCALE) + BigInt((match[2] ?? '').padEnd(SCALE, '0'));
  }
  const parsed = Number(amount);
  return Number.isFinite(parsed) ? BigInt(Math.round(parsed * 10 ** SCALE)) : 0n;
}

function fromUnits(units: bigint): string {
  const digits = units.toString().padStart(SCALE + 1, '0');
  return `${digits.slice(0, -SCALE)}.${digits.slice(-SCALE)}`;
}

/** The exact sum of decimal strings, as a decimal string. */
export function sumOf(amounts: readonly string[]): string {
  return fromUnits(amounts.reduce((total, amount) => total + toUnits(amount), 0n));
}

export interface Totals {
  readonly value: string;
  readonly weight: string;
  /** The customs value per kilogram, or null without weight. */
  readonly valuePerKg: number | null;
}

/** What the console works out for the officer: the totals and the value per kilogram. */
export function totalsOf(snapshot: Snapshot): Totals {
  const value = sumOf(snapshot.line_items.map((line) => line.customs_value));
  const weight = sumOf(snapshot.line_items.map((line) => line.gross_weight_kg));
  const kilograms = Number(weight);
  return { value, weight, valuePerKg: kilograms > 0 ? Number(value) / kilograms : null };
}

/** The line with the highest customs value, the lowest number breaking ties, as rules read it. */
export function mainLineOf(snapshot: Snapshot): Line | null {
  let main: Line | null = null;
  for (const line of snapshot.line_items) {
    const higher = main === null || toUnits(line.customs_value) > toUnits(main.customs_value);
    const tie = main !== null && toUnits(line.customs_value) === toUnits(main.customs_value);
    if (higher || (tie && main !== null && line.line_no < main.line_no)) {
      main = line;
    }
  }
  return main;
}
