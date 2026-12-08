import createClient, { type Client, type Middleware } from 'openapi-fetch';
import type { paths } from './schema';

export type ApiClient = Client<paths>;

export interface ApiClientOptions {
  /** The bearer token of the signed-in person, read at each request. */
  readonly getToken: () => string | null;
  /** Called when the API answers 401: the session has ended or the token was refused. */
  readonly onUnauthorized: () => void;
  readonly baseUrl?: string;
  readonly fetch?: typeof globalThis.fetch;
}

/**
 * The typed client for the Portorium API, generated from its OpenAPI description.
 * The console holds no authority: every request is checked by the API (ADR 0010).
 */
export function createApiClient(options: ApiClientOptions): ApiClient {
  const client = createClient<paths>({
    baseUrl: options.baseUrl ?? window.location.origin,
    ...(options.fetch ? { fetch: options.fetch } : {}),
  });
  const authenticate: Middleware = {
    onRequest({ request }) {
      const token = options.getToken();
      if (token) {
        request.headers.set('Authorization', `Bearer ${token}`);
      }
      return request;
    },
    onResponse({ response }) {
      if (response.status === 401) {
        options.onUnauthorized();
      }
      return response;
    },
  };
  client.use(authenticate);
  return client;
}
