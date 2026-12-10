import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { activeSettings, summary as found, workItem } from '../../test/declarations';
import { ADMIN_B, fakeApi, failure, ok, OFFICER, renderAt, version, type Handler } from '../../test/render-fixtures';

const page = (items: unknown[], total = items.length): Handler => () => ({
  status: 200,
  body: { data: items, error: null, meta: { total, limit: 50, offset: 0 } },
});

function inspection(status: string, owner: string, declarationId: string) {
  return workItem({
    declaration_id: declarationId,
    inspection: { id: `inspection-${declarationId}`, status, owner, opened_at: '2026-12-10T09:00:00Z', updated_at: '2026-12-10T09:30:00Z', sequence: 3 },
  });
}

const WAITING = [
  workItem({ declaration_id: 'DEV-2026-000301', channel: 'red', control_type: 'physical', channel_rank: { rank: 2, highest: 2 }, waiting_since: '2026-12-10T06:00:00Z' }),
  workItem({ declaration_id: 'DEV-2026-000302', waiting_since: '2026-12-10T08:00:00Z' }),
];

function api(handlers: Record<string, Handler> = {}) {
  return fakeApi({
    'GET /v1/settings/active': ok(activeSettings()),
    'GET /v1/plugins': ok([]),
    'GET /v1/inspections': (request) => {
      const status = new URL(request.url).searchParams.get('status');
      if (status === 'waiting') {
        return page(WAITING)(request);
      }
      const drafts = {
        open: [inspection('open', 'officer-m', 'DEV-2026-000201'), inspection('open', 'officer-n', 'DEV-2026-000209')],
        paused: [inspection('paused', 'officer-n', 'DEV-2026-000202')],
        pending_external: [inspection('pending_external', 'officer-m', 'DEV-2026-000203')],
      }[status ?? ''];
      // The API lists only the caller's own when asked (`mine`).
      const mine = new URL(request.url).searchParams.get('mine') === 'true';
      return page((drafts ?? []).filter((item) => !mine || item.inspection?.owner === 'officer-m'))(request);
    },
    ...handlers,
  });
}

describe("the officer's home", () => {
  it('lists the declarations waiting, oldest first, by what to do, with no reason and no count of reasons', async () => {
    renderAt('/', { api: api(), session: OFFICER });

    const list = await screen.findByRole('list', { name: 'Waiting for an inspection' });
    const rows = within(list).getAllByRole('listitem');
    expect(rows.map((row) => within(row).getByText(/DEV-2026/).textContent)).toEqual(['DEV-2026-000301', 'DEV-2026-000302']);
    expect(rows[0]).toHaveTextContent('Examine the goods');
    expect(rows[0]).toHaveTextContent('Red channel');
    expect(rows[1]).toHaveTextContent('Check the declaration against its supporting documents');
    expect(within(rows[0] as HTMLElement).getByRole('link')).toHaveAttribute('href', '/declarations/DEV-2026-000301');
    expect(list.textContent).not.toMatch(/reason|point|rule/i);
    expect(screen.getByRole('status')).toHaveTextContent('2 declarations are waiting for an inspection.');
  });

  it('starts the oldest declaration waiting and lands on its inspection', async () => {
    const fake = api({ 'POST /v1/inspections/next': ok({ id: 'inspection-new' }, 201), 'GET /v1/inspections/inspection-new': failure(404, 'not_found') });
    const { router } = renderAt('/', { api: fake, session: OFFICER });

    await userEvent.click(await screen.findByRole('button', { name: /Start next/ }));

    expect(fake.requests.some((request) => request.method === 'POST' && request.url.endsWith('/v1/inspections/next'))).toBe(true);
    await screen.findByRole('heading', { level: 1, name: 'Inspection' });
    expect(router.state.location.pathname).toBe('/inspections/inspection-new');
  });

  it('says so when another officer took the last declaration', async () => {
    renderAt('/', { api: api({ 'POST /v1/inspections/next': failure(404, 'nothing_waiting') }), session: OFFICER });

    await userEvent.click(await screen.findByRole('button', { name: /Start next/ }));

    expect(await screen.findByText(/another officer took the last one/)).toBeInTheDocument();
  });

  it('says plainly when nothing is waiting, and offers no "start next"', async () => {
    const empty = api({ 'GET /v1/inspections': page([]) });
    renderAt('/', { api: empty, session: OFFICER });

    expect(await screen.findByText('Nothing is waiting.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Start next/ })).not.toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('Nothing is waiting for an inspection right now.');
  });

  it('offers to try again when the list cannot be read', async () => {
    renderAt('/', { api: api({ 'GET /v1/inspections': failure(503, 'unavailable') }), session: OFFICER });

    const alerts = await screen.findAllByRole('alert');
    expect(alerts[0]).toHaveTextContent('Something went wrong on the server');
    expect(within(alerts[0] as HTMLElement).getByRole('button', { name: 'Try again' })).toBeInTheDocument();
  });

  it("shows the officer's own inspections in progress, as the API lists them for their owner", async () => {
    const fake = api();
    renderAt('/', { api: fake, session: OFFICER });

    const mine = await screen.findByRole('region', { name: 'Your inspections in progress' });
    const links = await within(mine).findAllByRole('link');
    expect(links.map((link) => link.getAttribute('href'))).toEqual(['/declarations/DEV-2026-000201', '/declarations/DEV-2026-000203']);
    expect(mine).toHaveTextContent('Being inspected');
    expect(mine).toHaveTextContent('Waiting for an outside result');
    const asked = fake.requests
      .map((request) => new URL(request.url))
      .filter((url) => url.pathname === '/v1/inspections' && url.searchParams.get('status') !== 'waiting');
    expect(asked.map((url) => url.searchParams.get('mine'))).toEqual(['true', 'true', 'true']);
  });

  it('opens the search with the number typed', async () => {
    renderAt('/', { api: api({ 'GET /v1/declarations': page([found()]) }), session: OFFICER });

    await userEvent.type(await screen.findByRole('textbox', { name: 'Declaration number' }), 'DEV-2026-0003{Enter}');

    const dialog = await screen.findByRole('dialog', { name: 'Find a declaration' });
    expect(within(dialog).getByRole('combobox')).toHaveValue('DEV-2026-0003');
  });

  it('is in French for a French reader', async () => {
    renderAt('/', { api: api(), session: OFFICER, lang: 'fr' });

    expect(await screen.findByRole('button', { name: /Commencer la suivante/ })).toBeInTheDocument();
    expect(await screen.findByText('Procédez à la visite des marchandises')).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('2 déclarations attendent un contrôle.');
  });

  it('is the findings list for anyone else', async () => {
    renderAt('/', {
      api: fakeApi({ 'GET /v1/taxonomies/active': ok(version()), 'GET /v1/taxonomies': ok([]) }),
      session: ADMIN_B,
    });

    expect(await screen.findByRole('heading', { level: 1, name: 'Findings list' })).toBeInTheDocument();
  });
});
