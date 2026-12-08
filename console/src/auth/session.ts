import type { Role } from './permissions';

/** Who is signed in. Kept in sessionStorage, so it ends with the browser tab. */
export interface Session {
  readonly token: string;
  readonly expiresAt: string;
  readonly subject: string;
  /** How the console names the person; the API knows only the subject. */
  readonly name: string;
  readonly roles: readonly Role[];
}

const KEY = 'portorium.session';

function storage(): Storage | null {
  try {
    return window.sessionStorage;
  } catch {
    return null;
  }
}

export function readSession(now: Date = new Date()): Session | null {
  const raw = storage()?.getItem(KEY);
  if (!raw) {
    return null;
  }
  try {
    const value: unknown = JSON.parse(raw);
    if (!isSession(value) || new Date(value.expiresAt) <= now) {
      clearSession();
      return null;
    }
    return value;
  } catch {
    clearSession();
    return null;
  }
}

export function writeSession(session: Session): void {
  try {
    storage()?.setItem(KEY, JSON.stringify(session));
  } catch {
    // Storage can be full or blocked; the session then lasts as long as the page.
  }
}

export function clearSession(): void {
  try {
    storage()?.removeItem(KEY);
  } catch {
    // Nothing to clear.
  }
}

function isSession(value: unknown): value is Session {
  if (typeof value !== 'object' || value === null) {
    return false;
  }
  const record = value as Record<string, unknown>;
  return (
    typeof record.token === 'string' &&
    typeof record.expiresAt === 'string' &&
    typeof record.subject === 'string' &&
    typeof record.name === 'string' &&
    Array.isArray(record.roles) &&
    record.roles.every((role) => typeof role === 'string')
  );
}
