/**
 * Failures of an API call, read from the response envelope
 * (`{"data": null, "error": {"code", "message", "details"}}`) and kept as values the
 * screens turn into plain words.
 */

export interface ProblemDetail {
  /** Where the request was wrong, such as `types.3.code`; empty for the whole document. */
  readonly path: string;
  readonly message: string;
}

export const NETWORK = 'network';
export const UNREADABLE = 'unreadable';

/** Whether trying again may help: the network, an unreadable answer, or the server failing. */
export function isTransient(error: unknown): boolean {
  return error instanceof ApiProblem && (error.code === NETWORK || error.code === UNREADABLE || error.status >= 500);
}

export class ApiProblem extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: readonly ProblemDetail[];
  /** The X-Request-ID of the answer, which an administrator can find in the logs. */
  readonly requestId: string | null;

  constructor(init: {
    status: number;
    code: string;
    message: string;
    details?: readonly ProblemDetail[];
    requestId?: string | null;
  }) {
    super(init.message);
    this.name = 'ApiProblem';
    this.status = init.status;
    this.code = init.code;
    this.details = init.details ?? [];
    this.requestId = init.requestId ?? null;
  }
}

interface FetchResult<T> {
  readonly data?: { readonly data: T };
  readonly error?: unknown;
  readonly response: Response;
}

/** The `data` of a successful envelope, or an `ApiProblem` describing what went wrong. */
export async function unwrap<T>(request: Promise<FetchResult<T>>): Promise<T> {
  let result: FetchResult<T>;
  try {
    result = await request;
  } catch (error) {
    // A body that is not JSON fails to parse; a request that never got an answer fails to fetch.
    if (error instanceof SyntaxError) {
      throw new ApiProblem({ status: 0, code: UNREADABLE, message: 'The answer could not be read.' });
    }
    throw new ApiProblem({ status: 0, code: NETWORK, message: 'The server cannot be reached.' });
  }
  if (result.response.ok && result.data !== undefined) {
    return result.data.data;
  }
  throw problemFrom(result.response, result.error);
}

function problemFrom(response: Response, body: unknown): ApiProblem {
  const error = envelopeError(body);
  return new ApiProblem({
    status: response.status,
    code: error?.code ?? UNREADABLE,
    message: error?.message ?? response.statusText,
    details: error ? detailsOf(error.details) : [],
    requestId: response.headers.get('X-Request-ID'),
  });
}

interface EnvelopeError {
  readonly code: string;
  readonly message: string;
  readonly details: unknown;
}

function envelopeError(body: unknown): EnvelopeError | null {
  if (!isRecord(body) || !isRecord(body.error)) {
    return null;
  }
  const { code, message, details } = body.error;
  if (typeof code !== 'string' || typeof message !== 'string') {
    return null;
  }
  return { code, message, details };
}

const VALUE_ERROR = /^Value error, /;
const DOCUMENT_PROBLEM_SEPARATOR = '; ';

/**
 * The validation details of a 422, one per problem. A document-wide check reports every
 * problem in one message joined by "; " (see docs/outcomes.md), so it is split here.
 */
export function detailsOf(details: unknown): readonly ProblemDetail[] {
  if (!Array.isArray(details)) {
    return [];
  }
  return details.flatMap((item: unknown): ProblemDetail[] => {
    if (!isRecord(item) || typeof item.message !== 'string') {
      return [];
    }
    const rawPath = typeof item.path === 'string' ? item.path : '';
    const path = rawPath.replace(/^body\.?/, '');
    const message = item.message.replace(VALUE_ERROR, '');
    if (path === '') {
      return message.split(DOCUMENT_PROBLEM_SEPARATOR).map((part) => ({ path, message: part }));
    }
    return [{ path, message }];
  });
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}
