import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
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
import type { TaxonomyVersion } from '../../lib/taxonomy';

const draftDocument = taxonomyDocument({
  types: taxonomyDocument().types.map((type) =>
    type.code === 'VAL.001'
      ? { ...type, label: text('Undervaluation', 'Minoration de la valeur'), keywords: { ...type.keywords, en: ['undervaluation', 'low price', 'under-invoicing'] } }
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

function api(extra: Record<string, Handler> = {}) {
  return fakeApi({
    'GET /v1/taxonomies/2': ok(draft),
    'GET /v1/taxonomies/active': ok(version()),
    'GET /v1/taxonomies': ok([summary({ version: 2, status: 'draft' }), summary()]),
    ...extra,
  });
}

describe('a draft under review', () => {
  it('says who wrote it and shows what changed since the version in force', async () => {
    renderAt('/versions/2', { api: api() });

    const review = await screen.findByRole('region', { name: 'Your review is needed' });
    expect(review).toHaveTextContent('Written by admin-a');
    const changes = await screen.findByRole('region', { name: /What changed since the version in force \(version 1\)/ });
    expect(changes).toHaveTextContent('1 type changed · 0 added · 0 removed');
    expect(changes).toHaveTextContent('Name (French)');
    expect(changes).toHaveTextContent('Sous-évaluation');
    expect(changes).toHaveTextContent('Minoration de la valeur');
    expect(changes).toHaveTextContent('Search words (English)');
    expect(changes).toHaveTextContent('+ under-invoicing');
  });

  it('tells the author why they cannot approve it, and offers no approval', async () => {
    renderAt('/versions/2', { api: api(), session: ADMIN_A });

    expect(await screen.findByText(/You wrote this version, so you cannot approve it/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Approve/ })).not.toBeInTheDocument();
  });

  it('offers no review to someone without the permission', async () => {
    renderAt('/versions/2', { api: api(), session: OFFICER });

    expect(await screen.findByText(/Only a risk administrator other than its author/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Approve/ })).not.toBeInTheDocument();
  });

  it('needs a reason to reject, and says so where the reason goes', async () => {
    const fake = api();
    renderAt('/versions/2', { api: fake });

    await userEvent.click(await screen.findByRole('button', { name: 'Reject' }));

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

    await userEvent.type(await screen.findByRole('textbox', { name: 'Comment' }), 'Checked with the valuation team');
    await userEvent.click(screen.getByRole('button', { name: 'Approve version 2' }));

    expect(await screen.findByText('Version 2 is approved and now in force.')).toBeInTheDocument();
    const request = fake.requests.find((item) => item.url.endsWith('/approve'));
    expect(await request?.json()).toEqual({ comment: 'Checked with the valuation team' });
  });

  it('rejects with the reason given', async () => {
    const rejected = { ...draft, status: 'rejected', reviewed_by: 'admin-b', reviewed_at: '2026-12-08T12:00:00Z', review_comment: 'Wrong label' };
    const fake = api({ 'POST /v1/taxonomies/2/reject': ok(rejected) });
    renderAt('/versions/2', { api: fake });

    await userEvent.type(await screen.findByRole('textbox', { name: 'Comment' }), 'Wrong label');
    await userEvent.click(screen.getByRole('button', { name: 'Reject' }));

    expect(await screen.findByText('Version 2 is rejected.')).toBeInTheDocument();
    const request = fake.requests.find((item) => item.url.endsWith('/reject'));
    expect(await request?.json()).toEqual({ comment: 'Wrong label' });
  });

  it('explains a refusal by the server in plain words', async () => {
    renderAt('/versions/2', { api: api({ 'POST /v1/taxonomies/2/approve': failure(403, 'separation_of_duties') }) });

    await userEvent.click(await screen.findByRole('button', { name: 'Approve version 2' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('You wrote this version, so you cannot approve it');
  });

  it('marks the changed types in the content', async () => {
    renderAt('/versions/2', { api: api() });

    const row = await screen.findByRole('link', { name: /VAL\.001\s*Undervaluation\s*Changed/ });
    expect(row).toBeInTheDocument();
  });
});

describe('the versions list', () => {
  it('lists every version with its status, author, reviewer and fingerprint', async () => {
    renderAt('/versions', { api: api(), session: ADMIN_B });

    const table = await screen.findByRole('table', { name: 'All versions, newest first' });
    const rows = within(table).getAllByRole('row').slice(1);
    expect(rows[0]).toHaveTextContent(/Version 2\s*Awaiting approval/);
    expect(rows[1]).toHaveTextContent(/Version 1\s*In force/);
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
    await userEvent.click(screen.getByRole('button', { name: 'Create the draft' }));

    const problems = await screen.findByRole('alert');
    expect(within(problems).getByRole('heading')).toHaveTextContent('The server found 3 problems in this file');
    const items = within(problems).getAllByRole('listitem').map((item) => item.textContent);
    expect(items).toEqual([
      'type VAL.001: it cannot conflict with itself',
      "category VAL label has no 'fr' text",
      'types.2.codeString should match pattern',
    ]);
    await waitFor(() => expect(within(problems).getByRole('heading')).toHaveFocus());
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

  it('offers no new version to an administrator who can only approve', async () => {
    renderAt('/versions', { api: api(), session: OFFICER });

    expect(await screen.findByText('Your role does not allow this.')).toBeInTheDocument();
  });
});
