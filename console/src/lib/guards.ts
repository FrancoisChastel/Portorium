/**
 * Structural checks for data received from the API, before anything renders it. They check
 * shapes, not values, so a code the console does not know yet passes and is shown as it is.
 */
export type Check = (value: unknown) => boolean;

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

export function isString(value: unknown): value is string {
  return typeof value === 'string';
}

export function isList(value: unknown, check: Check): value is unknown[] {
  return Array.isArray(value) && value.every(check);
}

export function optional(check: Check): Check {
  return (value) => value === undefined || value === null || check(value);
}

/** Text in several languages: a record of strings, by language tag. */
export function isText(value: unknown): boolean {
  return isRecord(value) && Object.values(value).every(isString);
}

export function has(value: unknown, shape: Readonly<Record<string, Check>>): boolean {
  return isRecord(value) && Object.entries(shape).every(([key, check]) => check(value[key]));
}
