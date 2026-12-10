import { render } from '@testing-library/react';
import { createMemoryRouter, RouterProvider } from 'react-router';
import type { Role } from '../auth/permissions';
import type { Session } from '../auth/session';
import type { Lang } from '../i18n/catalogue';
import { QueryClient } from '@tanstack/react-query';
import { Providers } from '../providers';
import { routes } from '../routes';

/** Plays the API: one handler per "METHOD /path", each answering with a status and a body. */
export type Handler = (request: Request) => { status: number; body?: unknown; headers?: Record<string, string> };

export interface FakeApi {
  readonly fetch: typeof globalThis.fetch;
  readonly requests: Request[];
}

export function fakeApi(handlers: Record<string, Handler>): FakeApi {
  const requests: Request[] = [];
  const fetch = (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const request = input instanceof Request ? input : new Request(input, init);
    requests.push(request.clone());
    const url = new URL(request.url);
    const handler = handlers[`${request.method} ${url.pathname}`];
    if (!handler) {
      return Promise.resolve(
        json(404, { data: null, error: { code: 'not_found', message: 'No such resource.', details: null }, meta: null }),
      );
    }
    const answer = handler(request);
    return Promise.resolve(json(answer.status, answer.body ?? null, answer.headers));
  };
  return { fetch, requests };
}

function json(status: number, body: unknown, headers: Record<string, string> = {}): Response {
  return new Response(status === 204 ? null : JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', 'X-Request-ID': 'req-test', ...headers },
  });
}

export const ok = (data: unknown, status = 200) => () => ({ status, body: { data, error: null, meta: null } });

export const failure =
  (status: number, code: string, details: unknown = null) =>
  () => ({ status, body: { data: null, error: { code, message: code, details }, meta: null } });

export function session(subject: string, role: Role, name = subject): Session {
  return { token: `token-${subject}`, expiresAt: '2999-01-01T00:00:00Z', subject, name, roles: [role] };
}

export const ADMIN_A = session('admin-a', 'risk_admin', 'A. Novak');
export const ADMIN_B = session('admin-b', 'risk_admin', 'B. Silva');
export const OFFICER = session('officer-m', 'verifier', 'M. Okafor');

interface RenderOptions {
  readonly api: FakeApi;
  readonly session?: Session | null;
  readonly lang?: Lang;
}

/** The whole console at `path` (with a navigation `state` if given), signed in, talking to the fake API. */
export function renderAt(
  path: string | { readonly pathname: string; readonly state: unknown },
  { api, session: signedIn = ADMIN_B, lang = 'en' }: RenderOptions,
) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  const result = render(
    <Providers lang={lang} session={signedIn} fetch={api.fetch} baseUrl="http://console.test" queryClient={queryClient}>
      <RouterProvider router={router} />
    </Providers>,
  );
  return { ...result, router, queryClient };
}

/** Development sign-in offered, as `make dev` runs the API. */
export const DEV_SIGN_IN = { 'GET /v1/console/config': ok({ dev_sign_in: true }) };
