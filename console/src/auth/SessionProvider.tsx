import { useQueryClient } from '@tanstack/react-query';
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { createApiClient, type ApiClient } from '../api/client';
import { can, type ConsolePermission } from './permissions';
import { clearSession, readSession, writeSession, type Session } from './session';

/** Why the last session ended, so the sign-in page can say so. */
export type SessionEnd = 'signed-out' | 'expired';

interface SessionState {
  readonly session: Session | null;
  readonly ended: SessionEnd | null;
  readonly api: ApiClient;
  readonly signIn: (session: Session) => void;
  readonly signOut: (reason: SessionEnd) => void;
}

const SessionContext = createContext<SessionState | null>(null);

/** Browsers run a longer timer at once; a session that long is ended by the API's 401 instead. */
const MAX_TIMER_MS = 2_147_483_647;

interface SessionProviderProps {
  readonly children: ReactNode;
  readonly initial?: Session | null;
  /** Tests pass a fetch that plays the API. */
  readonly fetch?: typeof globalThis.fetch;
  readonly baseUrl?: string;
}

export function SessionProvider({ children, initial, fetch, baseUrl }: SessionProviderProps) {
  const [session, setSession] = useState<Session | null>(() => (initial === undefined ? readSession() : initial));
  const [ended, setEnded] = useState<SessionEnd | null>(null);
  const token = useRef<string | null>(session?.token ?? null);
  token.current = session?.token ?? null;

  // Whatever was fetched belongs to the person who fetched it: the next one starts empty.
  const queries = useQueryClient();

  const signOut = useCallback(
    (reason: SessionEnd) => {
      clearSession();
      queries.clear();
      setSession(null);
      setEnded(reason);
    },
    [queries],
  );

  const signIn = useCallback(
    (next: Session) => {
      queries.clear();
      writeSession(next);
      setSession(next);
      setEnded(null);
    },
    [queries],
  );

  const api = useMemo(
    () =>
      createApiClient({
        getToken: () => token.current,
        onUnauthorized: () => {
          if (token.current !== null) {
            signOut('expired');
          }
        },
        ...(fetch ? { fetch } : {}),
        ...(baseUrl ? { baseUrl } : {}),
      }),
    [fetch, baseUrl, signOut],
  );

  useEffect(() => {
    if (session === null) {
      return undefined;
    }
    const remaining = new Date(session.expiresAt).getTime() - Date.now();
    if (remaining > MAX_TIMER_MS) {
      return undefined;
    }
    const timer = window.setTimeout(() => signOut('expired'), Math.max(remaining, 0));
    return () => window.clearTimeout(timer);
  }, [session, signOut]);

  const value = useMemo(() => ({ session, ended, api, signIn, signOut }), [session, ended, api, signIn, signOut]);
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

function useSessionState(): SessionState {
  const value = useContext(SessionContext);
  if (value === null) {
    throw new Error('Session hooks must be used inside a SessionProvider');
  }
  return value;
}

export function useSession() {
  const { session, ended, signIn, signOut } = useSessionState();
  return { session, ended, signIn, signOut };
}

/** The signed-in person; only for screens behind RequireSession. */
export function useSignedIn(): Session {
  const { session } = useSessionState();
  if (session === null) {
    throw new Error('useSignedIn needs a session');
  }
  return session;
}

export function useApi(): ApiClient {
  return useSessionState().api;
}

/** Whether the signed-in person's roles allow `permission`. The API still decides. */
export function useCan(permission: ConsolePermission): boolean {
  const { session } = useSessionState();
  return session !== null && can(session.roles, permission);
}
