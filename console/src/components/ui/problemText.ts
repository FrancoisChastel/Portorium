import { ApiProblem, NETWORK, UNREADABLE } from '../../api/problems';
import type { MessageKey } from '../../i18n/catalogue';

const KNOWN: Readonly<Record<string, MessageKey>> = {
  [NETWORK]: 'problem.network',
  [UNREADABLE]: 'problem.unreadable',
  unauthenticated: 'problem.unauthenticated',
  forbidden: 'problem.forbidden',
  role_conflict: 'problem.roleConflict',
  separation_of_duties: 'problem.separationOfDuties',
  not_found: 'problem.notFound',
  conflict: 'problem.conflict',
  invalid_request: 'problem.invalidRequest',
  payload_too_large: 'problem.payloadTooLarge',
  method_not_allowed: 'problem.unexpected',
  internal_error: 'problem.server',
  unavailable: 'problem.server',
};

/** The catalogue key that says, in plain words, what went wrong. */
export function problemKey(error: unknown): MessageKey {
  if (error instanceof ApiProblem) {
    return KNOWN[error.code] ?? (error.status >= 500 ? 'problem.server' : 'problem.unexpected');
  }
  return 'problem.unexpected';
}

export function requestIdOf(error: unknown): string | null {
  return error instanceof ApiProblem ? error.requestId : null;
}
