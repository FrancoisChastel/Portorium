import { describe, expect, it } from 'vitest';
import { ApiProblem, NETWORK, detailsOf, unwrap } from './problems';

function response(status: number, headers: Record<string, string> = {}): Response {
  return new Response(null, { status, headers });
}

describe('unwrap', () => {
  it('returns the data of a successful envelope', async () => {
    await expect(unwrap(Promise.resolve({ data: { data: 42 }, response: response(200) }))).resolves.toBe(42);
  });

  it('turns an error envelope into a problem with its request id', async () => {
    const error = { data: null, error: { code: 'separation_of_duties', message: 'No.', details: null }, meta: null };

    const problem = await unwrap(Promise.resolve({ error, response: response(403, { 'X-Request-ID': 'req-1' }) })).catch(
      (caught: unknown) => caught,
    );

    expect(problem).toBeInstanceOf(ApiProblem);
    expect(problem).toMatchObject({ status: 403, code: 'separation_of_duties', requestId: 'req-1' });
  });

  it('reports a server that cannot be reached', async () => {
    const problem = await unwrap(Promise.reject(new TypeError('Failed to fetch'))).catch((caught: unknown) => caught);

    expect(problem).toMatchObject({ status: 0, code: NETWORK });
  });
});

describe('detailsOf', () => {
  it('splits a document-wide validation message into one problem each', () => {
    const details = [
      {
        path: 'body',
        message: "Value error, type VAL.001: it cannot conflict with itself; category VAL label has no 'fr' text; and 3 more",
      },
      { path: 'body.types.3.code', message: 'String should match pattern' },
    ];

    expect(detailsOf(details)).toEqual([
      { path: '', message: 'type VAL.001: it cannot conflict with itself' },
      { path: '', message: "category VAL label has no 'fr' text" },
      { path: '', message: 'and 3 more' },
      { path: 'types.3.code', message: 'String should match pattern' },
    ]);
  });

  it('ignores details it cannot read', () => {
    expect(detailsOf(null)).toEqual([]);
    expect(detailsOf([{ where: 'x' }, 'text'])).toEqual([]);
  });
});
