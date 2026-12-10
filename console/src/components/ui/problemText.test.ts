import { describe, expect, it } from 'vitest';
import { ApiProblem } from '../../api/problems';
import { problemKey } from './problemText';

describe('problemKey', () => {
  it('names an account whose roles may not be held together, not a plain refusal', () => {
    const refused = new ApiProblem({ status: 403, code: 'role_conflict', message: 'No.' });

    expect(problemKey(refused)).toBe('problem.roleConflict');
  });

  it('falls back on what the status says for a code it does not know', () => {
    expect(problemKey(new ApiProblem({ status: 409, code: 'something_new', message: 'No.' }))).toBe('problem.unexpected');
    expect(problemKey(new ApiProblem({ status: 503, code: 'something_new', message: 'No.' }))).toBe('problem.server');
  });
});
