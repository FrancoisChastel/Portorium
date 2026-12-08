import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import type { TaxonomyVersion } from '../../lib/taxonomy';
import {
  ADMIN_A,
  ADMIN_B,
  fakeApi,
  failure,
  findingType,
  ok,
  OFFICER,
  renderAt,
  summary,
  taxonomyDocument,
  text,
  version,
  type Handler,
} from '../../test/render-fixtures';

const draftDocument = taxonomyDocument({
  types: taxonomyDocument().types.map((type) =>
    type.code === 'VAL.001'
      ? {
          ...type,
          label: text('Undervaluation', 'Minoration de la valeur'),
          keywords: { ...type.keywords, en: ['undervaluation', 'low price', 'under-invoicing'] },
          fields: (type.fields ?? []).map((item) =>
            item.name === 'declared_value' ? { ...item, label: text('Declared value', 'Valeur déclarée par le déclarant') } : item,
          ),
        }
      : type,
  ),
});

const draft = version({
  version: 2,
  status: 'draft',
  document: draftDocument as unknown as TaxonomyVersion['document'],
  created_at: '2026-12-08T11:00:00Z',
  reviewed_by: null,
  reviewed_at: null,
});

/** Plays the API, which answers a later read with what a review just wrote. */
function api(extra: Record<string, Handler> = {}) {
  let current: unknown = draft;
  const recording = (handler: Handler): Handler => (request) => {
    const answer = handler(request);
    if (answer.status === 200) {
      current = (answer.body as { data: unknown }).data;
    }
    return answer;
  };
  const reviews = Object.fromEntries(
    Object.entries(extra).map(([route, handler]) => [route, route.includes('/2/') ? recording(handler) : handler]),
  );
  return fakeApi({
    'GET /v1/taxonomies/2': () => ok(current)(),
    'GET /v1/taxonomies/active': ok(version()),
    'GET /v1/taxonomies': ok([summary({ version: 2, status: 'draft' }), summary()]),
    ...reviews,
  });
}

async function enabled(name: string | RegExp): Promise<HTMLElement> {
  const button = await screen.findByRole('button', { name });
  await waitFor(() => {
    expect(button).toBeEnabled();
  });
  return button;
}

describe('a draft under review', () => {
  it('says who wrote it, then shows what changed, then asks for the decision', async () => {
    renderAt('/versions/2', { api: api() });

    const review = await screen.findByRole('region', { name: 'Your review is needed' });
    expect(review).toHaveTextContent('Written by A. Novak (admin-a)');
    const changes = await screen.findByRole('region', { name: /What changed since the version in force \(version 1\)/ });
    expect(changes).toHaveTextContent('1 type changed · 0 added · 0 removed');
    expect(changes).toHaveTextContent('Name (French)');
    expect(changes).toHaveTextContent('Minoration de la valeur');
    expect(changes).toHaveTextContent('Field “Declared value”: name (French)');
    expect(changes).toHaveTextContent('Valeur déclarée par le déclarant');
    expect(changes).toHaveTextContent('Search words (English)');
    expect(changes).toHaveTextContent('+ under-invoicing');
    const decision = screen.getByRole('region', { name: 'Your decision' });
    expect(changes.compareDocumentPosition(decision) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(review.compareDocumentPosition(changes) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('holds the decision until the comparison is shown, and offers a retry when it fails', async () => {
    renderAt('/versions/2', { api: api({ 'GET /v1/taxonomies/active': failure(503, 'unavailable') }) });

    const problem = await screen.findByRole('alert');
    expect(problem).toHaveTextContent('The comparison with the version in force could not be loaded');
    expect(within(problem).getByRole('button', { name: 'Try again' })).toBeInTheDocument();
    expect(screen.queryByText(/No version is in force yet/)).not.toBeInTheDocument();
    const approve = screen.getByRole('button', { name: 'Approve version 2' });
    expect(approve).toBeDisabled();
    expect(approve).toHaveAccessibleDescription(/could not be loaded/);
    expect(screen.getByRole('button', { name: 'Reject' })).toBeDisabled();
  });

  it('tells the author why they cannot approve, and lets them withdraw with a reason', async () => {
    const withdrawn = { ...draft, status: 'rejected', reviewed_by: 'admin-a', reviewed_at: '2026-12-08T12:00:00Z', review_comment: 'Wrong file' };
    const fake = api({ 'POST /v1/taxonomies/2/reject': ok(withdrawn) });
    renderAt('/versions/2', { api: fake, session: ADMIN_A });

    expect(await screen.findByText(/You wrote this version, so you cannot approve it/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Approve/ })).not.toBeInTheDocument();
    const withdraw = await enabled('Withdraw this draft');
    await userEvent.click(withdraw);
    expect(screen.getByRole('textbox', { name: 'Reason' })).toHaveAccessibleDescription(/Say why you withdraw this draft/);

    await userEvent.type(screen.getByRole('textbox', { name: 'Reason' }), 'Wrong file');
    await userEvent.click(withdraw);

    expect(await screen.findByText('Version 2 is withdrawn.')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'This draft was withdrawn' })).toHaveFocus();
    const request = fake.requests.find((item) => item.url.endsWith('/reject'));
    expect(await request?.json()).toEqual({ comment: 'Wrong file' });
  });

  it('offers no review to someone without the permission', async () => {
    renderAt('/versions/2', { api: api(), session: OFFICER });

    expect(await screen.findByText(/Only a risk administrator other than its author/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Approve/ })).not.toBeInTheDocument();
  });

  it('needs a reason to reject, and says so where the reason goes', async () => {
    const fake = api();
    renderAt('/versions/2', { api: fake });

    await userEvent.click(await enabled('Reject'));

    const comment = screen.getByRole('textbox', { name: 'Comment' });
    expect(comment).toHaveAttribute('aria-invalid', 'true');
    expect(comment).toHaveAccessibleDescription(/Say why you reject this version/);
    expect(comment).toHaveFocus();
    expect(fake.requests.some((request) => request.url.endsWith('/reject'))).toBe(false);
  });

  it('approves, then shows the version in force and moves the focus to it', async () => {
    const approved = { ...draft, status: 'active', reviewed_by: 'admin-b', reviewed_at: '2026-12-08T12:00:00Z' };
    const fake = api({ 'POST /v1/taxonomies/2/approve': ok(approved) });
    renderAt('/versions/2', { api: fake });

    const approve = await enabled('Approve version 2');
    await userEvent.type(screen.getByRole('textbox', { name: 'Comment' }), 'Checked with the valuation team');
    await userEvent.click(approve);

    expect(await screen.findByText('Version 2 is approved and now in force.')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'This version is in force' })).toHaveFocus();
    expect(screen.queryByRole('region', { name: 'Your decision' })).not.toBeInTheDocument();
    const request = fake.requests.find((item) => item.url.endsWith('/approve'));
    expect(await request?.json()).toEqual({ comment: 'Checked with the valuation team' });
  });

  it('rejects with the reason given', async () => {
    const rejected = { ...draft, status: 'rejected', reviewed_by: 'admin-b', reviewed_at: '2026-12-08T12:00:00Z', review_comment: 'Wrong label' };
    const fake = api({ 'POST /v1/taxonomies/2/reject': ok(rejected) });
    renderAt('/versions/2', { api: fake });

    const reject = await enabled('Reject');
    await userEvent.type(screen.getByRole('textbox', { name: 'Comment' }), 'Wrong label');
    await userEvent.click(reject);

    expect(await screen.findByText('Version 2 is rejected.')).toBeInTheDocument();
    const request = fake.requests.find((item) => item.url.endsWith('/reject'));
    expect(await request?.json()).toEqual({ comment: 'Wrong label' });
  });

  it('explains a refusal by the server in plain words, with nothing to retry', async () => {
    renderAt('/versions/2', { api: api({ 'POST /v1/taxonomies/2/approve': failure(403, 'separation_of_duties') }) });

    await userEvent.click(await enabled('Approve version 2'));

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('You wrote this version, so you cannot approve it');
    expect(within(alert).queryByRole('button', { name: 'Try again' })).not.toBeInTheDocument();
  });

  it('marks the changed types in the content', async () => {
    renderAt('/versions/2', { api: api() });

    expect(await screen.findByRole('link', { name: /VAL\.001\s*Undervaluation\s*Changed/ })).toBeInTheDocument();
  });

  it('shows the fingerprint of the version itself', async () => {
    renderAt('/versions/2', { api: api() });

    expect(await screen.findByLabelText('About this version')).toHaveTextContent('3f2a9c1e7b4d');
  });
});

describe('the versions list', () => {
  it('lists every version with its status, author, reviewer and fingerprint', async () => {
    renderAt('/versions', { api: api(), session: ADMIN_B });

    const table = await screen.findByRole('table', { name: 'All versions, newest first' });
    const rows = within(table).getAllByRole('row').slice(1);
    expect(rows[0]).toHaveTextContent(/Version 2\s*Awaiting approval/);
    expect(rows[1]).toHaveTextContent(/Version 1\s*In force/);
    expect(rows[1]).toHaveTextContent('A. Novak admin-a');
    expect(rows[1]).toHaveTextContent('3f2a9c1e7b4d');
  });

  it('turns a refused upload into a readable list of problems', async () => {
    const details = [
      { path: 'body', message: "Value error, type VAL.001: it cannot conflict with itself; category VAL label has no 'fr' text" },
      { path: 'body.types.2.code', message: 'String should match pattern' },
    ];
    renderAt('/versions', { api: api({ 'POST /v1/taxonomies': failure(422, 'invalid_request', details) }), session: ADMIN_A });

    await userEvent.click(await screen.findByRole('button', { name: 'New version' }));
    const file = new File([JSON.stringify(taxonomyDocument({ types: [findingType()] }))], 'findings.json', { type: 'application/json' });
    await userEvent.upload(screen.getByLabelText('JSON file'), file);
    expect(screen.getByText('findings.json')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Create the draft' }));

    const problems = await screen.findByRole('alert');
    expect(within(problems).getByRole('heading')).toHaveTextContent('The server found 3 problems in this file');
    const items = within(problems).getAllByRole('listitem').map((item) => item.textContent);
    expect(items).toEqual([
      'type VAL.001: it cannot conflict with itself',
      "category VAL label has no 'fr' text",
      'types.2.codeString should match pattern',
    ]);
    await waitFor(() => {
      expect(within(problems).getByRole('heading')).toHaveFocus();
    });
  });

  it('offers a translated way to choose the file', async () => {
    renderAt('/versions', { api: api(), session: ADMIN_A, lang: 'fr' });

    await userEvent.click(await screen.findByRole('button', { name: 'Nouvelle version' }));

    expect(screen.getByText('Choisir un fichier')).toBeInTheDocument();
    expect(screen.getByText('Aucun fichier choisi')).toBeInTheDocument();
  });

  it('refuses a file that is not JSON before sending it', async () => {
    const fake = api();
    renderAt('/versions', { api: fake, session: ADMIN_A });

    await userEvent.click(await screen.findByRole('button', { name: 'New version' }));
    await userEvent.upload(screen.getByLabelText('JSON file'), new File(['{ nope'], 'x.json', { type: 'application/json' }));
    await userEvent.click(screen.getByRole('button', { name: 'Create the draft' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('This file is not valid JSON');
    expect(fake.requests.some((request) => request.method === 'POST')).toBe(false);
  });

  it('shows a reader the versions, without a way to add one', async () => {
    renderAt('/versions', { api: api(), session: OFFICER });

    expect(await screen.findByRole('table', { name: 'All versions, newest first' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'New version' })).not.toBeInTheDocument();
  });
});
