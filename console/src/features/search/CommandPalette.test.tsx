import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { activeSettings, declarationOut, RANKS, summary } from '../../test/declarations';
import { fakeApi, ok, OFFICER, renderAt, session, version, type Handler } from '../../test/render-fixtures';

const FOUND = [
  summary({ declaration_id: 'DEV-2026-000301', channel: 'red', control_type: 'physical', channel_rank: RANKS.red }),
  summary({ declaration_id: 'DEV-2026-000302' }),
];

function api(handlers: Record<string, Handler> = {}) {
  return fakeApi({
    'GET /v1/taxonomies/active': ok(version()),
    'GET /v1/taxonomies': ok([]),
    'GET /v1/settings/active': ok(activeSettings()),
    'GET /v1/plugins': ok([]),
    'GET /v1/declarations': (request) => {
      const q = new URL(request.url).searchParams.get('q') ?? '';
      const found = FOUND.filter((item) => item.declaration_id.toLowerCase().startsWith(q.toLowerCase()));
      return { status: 200, body: { data: found, error: null, meta: { total: found.length, limit: 8, offset: 0 } } };
    },
    'GET /v1/declarations/DEV-2026-000301': ok(declarationOut({ declaration_id: 'DEV-2026-000301' })),
    'GET /v1/declarations/DEV-2026-000302': ok(declarationOut()),
    ...handlers,
  });
}

async function openWithShortcut() {
  await screen.findByRole('heading', { level: 1, name: 'Findings list' });
  await userEvent.keyboard('{Control>}k{/Control}');
  return screen.getByRole('dialog', { name: 'Find a declaration' });
}

describe('the search for declarations', () => {
  it('opens with Ctrl+K from any screen, with the focus in the field', async () => {
    renderAt('/findings', { api: api(), session: OFFICER });

    const dialog = await openWithShortcut();

    expect(within(dialog).getByRole('combobox', { name: 'Declaration number' })).toHaveFocus();
    expect(within(dialog).getByRole('status')).toHaveTextContent('Type the first characters of the number');
  });

  it('finds declarations as the number is typed, and announces how many', async () => {
    const fake = api();
    renderAt('/findings', { api: fake, session: OFFICER });
    const dialog = await openWithShortcut();

    await userEvent.type(within(dialog).getByRole('combobox'), 'dev-2026-0003');

    const results = await within(dialog).findByRole('listbox', { name: 'Declarations found' });
    expect(await within(results).findAllByRole('option')).toHaveLength(2);
    expect(within(dialog).getByRole('status')).toHaveTextContent('2 declarations found.');
    const first = within(results).getAllByRole('option')[0];
    expect(first).toHaveTextContent('Examine the goods');
    expect(first).toHaveTextContent('Red channel');
    expect(first).toHaveTextContent('Waiting');
    expect(first?.textContent).not.toMatch(/reason|point/i);
    const asked = fake.requests.filter((request) => new URL(request.url).pathname === '/v1/declarations');
    expect(asked.length).toBeLessThan(4);
  });

  it('moves with the arrow keys, peeks at the one chosen and opens it with Enter', async () => {
    const { router } = renderAt('/findings', { api: api(), session: OFFICER });
    const dialog = await openWithShortcut();
    const field = within(dialog).getByRole('combobox');
    await userEvent.type(field, 'DEV');
    await within(dialog).findAllByRole('option');

    expect(field).toHaveAttribute('aria-activedescendant', 'found-DEV-2026-000301');
    await userEvent.keyboard('{ArrowDown}');
    expect(field).toHaveAttribute('aria-activedescendant', 'found-DEV-2026-000302');
    expect(within(dialog).getByRole('option', { name: /DEV-2026-000302/ })).toHaveAttribute('aria-selected', 'true');

    const peek = await within(dialog).findByRole('complementary', { name: 'DEV-2026-000302' });
    expect(await within(peek).findByText(/Leather footwear/)).toBeInTheDocument();
    expect(peek).toHaveTextContent('Check the declaration against its supporting documents');
    expect(peek).not.toHaveTextContent('Harbour Trading Ltd');

    await userEvent.keyboard('{Enter}');

    expect(await screen.findByRole('heading', { level: 1, name: /DEV-2026-000302/ })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe('/declarations/DEV-2026-000302');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('does not open a result of an earlier search while the new one is on its way', async () => {
    const { router } = renderAt('/findings', { api: api(), session: OFFICER });
    const dialog = await openWithShortcut();
    const field = within(dialog).getByRole('combobox');
    await userEvent.type(field, 'DEV');
    await within(dialog).findAllByRole('option');

    await userEvent.type(field, '-2026-000302{Enter}');

    expect(within(dialog).getByRole('listbox')).toHaveAttribute('aria-busy', 'true');
    expect(within(dialog).getByRole('status')).toHaveTextContent('Searching…');
    expect(router.state.location.pathname).toBe('/findings');
    await within(dialog).findByText('1 declaration found.');
    await userEvent.keyboard('{Enter}');
    expect(await screen.findByRole('heading', { level: 1, name: /DEV-2026-000302/ })).toBeInTheDocument();
  });

  it('names the importer in the quick look for an auditor, never for an officer', async () => {
    const auditor = session('auditor-e', 'auditor', 'E. Dubois');
    const full = declarationOut({ view: 'full' });
    renderAt('/findings', { api: api({ 'GET /v1/declarations/DEV-2026-000302': ok(full) }), session: auditor });
    const dialog = await openWithShortcut();

    await userEvent.type(within(dialog).getByRole('combobox'), 'DEV-2026-000302');

    const peek = await within(dialog).findByRole('complementary', { name: 'DEV-2026-000302' });
    expect(await within(peek).findByText('Harbour Trading Ltd')).toBeInTheDocument();
  });

  it('says what a number may hold, and asks nothing for what cannot be one', async () => {
    const fake = api();
    renderAt('/findings', { api: fake, session: OFFICER });
    const dialog = await openWithShortcut();

    await userEvent.type(within(dialog).getByRole('combobox'), 'DEV 2026');

    expect(await within(dialog).findByText(/holds only letters, digits/)).toBeInTheDocument();
    expect(fake.requests.some((request) => new URL(request.url).pathname === '/v1/declarations')).toBe(false);
  });

  it('says so when nothing starts with what was typed', async () => {
    renderAt('/findings', { api: api(), session: OFFICER });
    const dialog = await openWithShortcut();

    await userEvent.type(within(dialog).getByRole('combobox'), 'XYZ');

    expect(await within(dialog).findByText('No declaration starts with “XYZ”.')).toBeInTheDocument();
  });

  it('opens from the button in the bar too, and gives the focus back when it closes', async () => {
    renderAt('/findings', { api: api(), session: OFFICER });
    const trigger = await screen.findByRole('button', { name: 'Find a declaration' });

    await userEvent.click(trigger);
    const dialog = screen.getByRole('dialog', { name: 'Find a declaration' });
    (dialog as HTMLDialogElement).close();

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });
});
