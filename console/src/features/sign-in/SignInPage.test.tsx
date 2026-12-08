import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { fakeApi, failure, ok, renderAt, summary, version } from '../../test/render-fixtures';

const signedIn = { token: 'signed-token', expires_at: '2999-01-01T00:00:00Z' };

function api() {
  return fakeApi({
    'POST /v1/dev/sign-in': ok(signedIn),
    'GET /v1/taxonomies/active': ok(version()),
    'GET /v1/taxonomies': ok([summary()]),
  });
}

describe('development sign-in', () => {
  it('warns that it is not for production and offers the five people', () => {
    renderAt('/sign-in', { api: api(), session: null });

    expect(screen.getByRole('note')).toHaveTextContent('Development sign-in, not for production.');
    const people = within(screen.getByRole('group', { name: 'Who are you?' })).getAllByRole('radio');
    expect(people).toHaveLength(5);
    expect(screen.getByRole('radio', { name: /A\. Novak.*Risk administrator/ })).toBeChecked();
  });

  it('signs in with the chosen person, keeps the token for this tab only and opens the findings list', async () => {
    const fake = api();
    renderAt('/sign-in', { api: fake, session: null });

    await userEvent.click(screen.getByRole('radio', { name: /M\. Okafor/ }));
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

    await userEvent.click(screen.getByRole('button', { name: 'Français' }));

    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Se connecter à la console');
    expect(screen.getByRole('note')).toHaveTextContent('à ne pas utiliser en production');
    expect(document.documentElement.lang).toBe('fr');
    expect(window.localStorage.getItem('portorium.language')).toBe('fr');
  });

  it('says plainly when the server offers no development sign-in', async () => {
    renderAt('/sign-in', { api: fakeApi({}), session: null });

    await userEvent.click(screen.getByRole('button', { name: /Sign in as/ }));

    expect(await screen.findByRole('alert')).toHaveTextContent('not available on this server');
  });

  it('sends a person whose session ended back to sign in, saying why', async () => {
    renderAt('/findings', {
      api: fakeApi({ 'GET /v1/taxonomies/active': failure(401, 'unauthenticated'), 'GET /v1/taxonomies': failure(401, 'unauthenticated') }),
    });

    await waitFor(() => expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Sign in to the console'));
    expect(screen.getByRole('status')).toHaveTextContent('Your session has ended');
  });
});

describe('where sign-in returns to', () => {
  it('returns to a page of the console, and nowhere else', async () => {
    const { destination } = await import('./SignInPage');

    expect(destination({ from: '/versions/2?type=VAL.001' })).toBe('/versions/2?type=VAL.001');
    expect(destination({ from: '//evil.example/x' })).toBe('/findings');
    expect(destination({ from: '/\\evil.example' })).toBe('/findings');
    expect(destination({ from: 'https://evil.example' })).toBe('/findings');
    expect(destination({ from: '/sign-in' })).toBe('/findings');
    expect(destination(null)).toBe('/findings');
  });
});
