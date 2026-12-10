import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { ADMIN_B, DEV_SIGN_IN, fakeApi, failure, ok, renderAt, summary, version } from '../../test/render-fixtures';
import { destination } from './SignInPage';

const signedIn = { token: 'signed-token', expires_at: '2999-01-01T00:00:00Z' };

function api() {
  return fakeApi({
    ...DEV_SIGN_IN,
    'POST /v1/dev/sign-in': ok(signedIn),
    'GET /v1/taxonomies/active': ok(version()),
    'GET /v1/taxonomies': ok([summary()]),
  });
}

describe('development sign-in', () => {
  it('warns that it is not for production and offers the seven people', async () => {
    renderAt('/sign-in', { api: api(), session: null });

    const people = await screen.findByRole('group', { name: 'Who are you?' });
    expect(screen.getByRole('note')).toHaveTextContent('Development sign-in, not for production.');
    expect(within(people).getAllByRole('radio')).toHaveLength(7);
    expect(screen.getByRole('radio', { name: /A\. Novak.*Risk administrator/ })).toBeChecked();
  });

  it('offers nobody when the server has no development sign-in, and says why', async () => {
    renderAt('/sign-in', { api: fakeApi({ 'GET /v1/console/config': ok({ dev_sign_in: false }) }), session: null });

    expect(
      await screen.findByRole('heading', { name: /identity provider is not available yet/ }),
    ).toBeInTheDocument();
    expect(screen.queryByRole('radio')).not.toBeInTheDocument();
    expect(screen.queryByRole('note')).not.toBeInTheDocument();
    expect(screen.getByRole('group', { name: 'Language' })).toBeInTheDocument();
  });

  it('explains when it cannot tell how to sign in, and lets you retry', async () => {
    renderAt('/sign-in', { api: fakeApi({ 'GET /v1/console/config': failure(503, 'unavailable') }), session: null });

    const alert = await screen.findByRole('alert');
    expect(within(alert).getByRole('button', { name: 'Try again' })).toBeInTheDocument();
    expect(screen.queryByRole('radio')).not.toBeInTheDocument();
  });

  it('signs in with the chosen person, keeps the token for this tab only and opens the findings list', async () => {
    const fake = api();
    renderAt('/sign-in', { api: fake, session: null });

    await userEvent.click(await screen.findByRole('radio', { name: /M\. Okafor/ }));
    await userEvent.click(screen.getByRole('button', { name: 'Sign in as M. Okafor' }));

    expect(await screen.findByRole('heading', { level: 1, name: 'Findings list' })).toBeInTheDocument();
    const request = fake.requests.find((item) => item.url.endsWith('/v1/dev/sign-in'));
    expect(await request?.json()).toEqual({ subject: 'officer-m', roles: ['verifier'] });
    expect(window.sessionStorage.getItem('portorium.session')).toContain('signed-token');
    expect(JSON.stringify({ ...window.localStorage })).not.toContain('signed-token');
    const later = fake.requests.find((item) => item.url.endsWith('/v1/taxonomies/active'));
    expect(later?.headers.get('Authorization')).toBe('Bearer signed-token');
  });

  it('switches the language at once, remembers it and sets the page language', async () => {
    renderAt('/sign-in', { api: api(), session: null });

    await userEvent.click(await screen.findByRole('button', { name: 'Français' }));

    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Se connecter à la console');
    expect(screen.getByRole('note')).toHaveTextContent('à ne pas utiliser en production');
    expect(document.documentElement.lang).toBe('fr');
    expect(window.localStorage.getItem('portorium.language')).toBe('fr');
  });

  it('sends a person whose session ended back to sign in, saying why', async () => {
    renderAt('/findings', {
      api: fakeApi({
        ...DEV_SIGN_IN,
        'GET /v1/taxonomies/active': failure(401, 'unauthenticated'),
        'GET /v1/taxonomies': failure(401, 'unauthenticated'),
      }),
    });

    await waitFor(() => {
      expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Sign in to the console');
    });
    expect(await screen.findByText(/Your session has ended/)).toHaveAttribute('role', 'status');
  });

  it('forgets what the previous person fetched, so the next one never sees it', async () => {
    const fake = api();
    const { queryClient } = renderAt('/findings', { api: fake, session: ADMIN_B });
    await screen.findByLabelText('About the version in force');

    await userEvent.click(screen.getByRole('button', { name: 'Sign out' }));

    expect(queryClient.getQueryCache().findAll({ queryKey: ['taxonomies'] })).toEqual([]);
    await userEvent.click(await screen.findByRole('radio', { name: /M\. Okafor/ }));
    await userEvent.click(screen.getByRole('button', { name: 'Sign in as M. Okafor' }));
    await screen.findByLabelText('About the version in force');
    const reads = fake.requests.filter((item) => item.url.endsWith('/v1/taxonomies/active'));
    expect(reads.map((item) => item.headers.get('Authorization'))).toEqual(['Bearer token-admin-b', 'Bearer signed-token']);
    expect(queryClient.getQueryCache().findAll({ queryKey: ['taxonomies', 'admin-b'] })).toEqual([]);
  });
});

describe('where sign-in returns to', () => {
  it('returns to a page of the console, and nowhere else', () => {
    expect(destination({ from: '/versions/2?type=VAL.001' })).toBe('/versions/2?type=VAL.001');
    expect(destination({ from: '//evil.example/x' })).toBe('/findings');
    expect(destination({ from: '/\\evil.example' })).toBe('/findings');
    expect(destination({ from: 'https://evil.example' })).toBe('/findings');
    expect(destination({ from: '/sign-in' })).toBe('/findings');
    expect(destination(null)).toBe('/findings');
  });
});
