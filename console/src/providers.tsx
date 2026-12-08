import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { useState, type ReactNode } from 'react';
import { ApiProblem, NETWORK } from './api/problems';
import { SessionProvider } from './auth/SessionProvider';
import type { Session } from './auth/session';
import type { Lang } from './i18n/catalogue';
import { I18nProvider } from './i18n/I18nProvider';

const MAX_RETRIES = 2;

/** Retry only what may succeed on a second try: the network, or the server failing. */
function shouldRetry(failures: number, error: unknown): boolean {
  const transient = error instanceof ApiProblem && (error.code === NETWORK || error.status >= 500);
  return transient && failures < MAX_RETRIES;
}

export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: shouldRetry, staleTime: 30_000, refetchOnWindowFocus: false },
      mutations: { retry: false },
    },
  });
}

interface ProvidersProps {
  readonly children: ReactNode;
  readonly lang?: Lang;
  readonly session?: Session | null;
  readonly fetch?: typeof globalThis.fetch;
  readonly baseUrl?: string;
  readonly queryClient?: QueryClient;
}

/** Language, session (with the API client) and server state, for the app and its tests. */
export function Providers({ children, lang, session, fetch, baseUrl, queryClient }: ProvidersProps) {
  const [client] = useState(() => queryClient ?? createQueryClient());
  return (
    <I18nProvider {...(lang ? { initial: lang } : {})}>
      <SessionProvider
        {...(session !== undefined ? { initial: session } : {})}
        {...(fetch ? { fetch } : {})}
        {...(baseUrl ? { baseUrl } : {})}
      >
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      </SessionProvider>
    </I18nProvider>
  );
}
