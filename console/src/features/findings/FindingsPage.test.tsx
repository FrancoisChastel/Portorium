import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import {
  ADMIN_A,
  ADMIN_B,
  EXAMPLE,
  fakeApi,
  failure,
  field,
  findingType,
  OFFICER,
  ok,
  renderAt,
  summary,
  taxonomyDocument,
  text,
  version,
} from '../../test/render-fixtures';

function api(active = version(), list = [summary()]) {
  return fakeApi({ 'GET /v1/taxonomies/active': ok(active), 'GET /v1/taxonomies': ok(list) });
}

describe('the findings list', () => {
  it('shows a loading state, then the version in force with its counts and fingerprint', async () => {
    renderAt('/findings', { api: api() });

    expect(await screen.findByRole('status')).toHaveTextContent('Loading the findings list');
    const strip = await screen.findByLabelText('About the version in force');
    expect(strip).toHaveTextContent('Version1');
    expect(strip).toHaveTextContent('Approved byB. Silva admin-b');
    expect(strip).toHaveTextContent('Categories2');
    expect(strip).toHaveTextContent('Finding types3');
    expect(within(strip).getByText('3f2a9c1e7b4d')).toBeInTheDocument();
  });

  it('says so, without retry, when the document cannot be shown', async () => {
    renderAt('/findings', { api: api(version({ document: { languages: 'en' } })) });

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('This findings list cannot be shown');
    expect(within(alert).queryByRole('button')).not.toBeInTheDocument();
  });

  it('shows a field type or a correction it does not know yet as it is, instead of failing', async () => {
    const document = taxonomyDocument({
      types: [
        findingType('VAL.001', {
          fields: [field('colour', { type: 'colour' as never, label: text('Colour', 'Couleur') })],
          correctable_from: [{ field: 'line.colour' as never, direction: 'sideways' as never, prefill: { colour: '$tint' as never } }],
          severity: 'critical' as never,
        }),
      ],
    });
    renderAt('/findings?type=VAL.001', { api: api(version({ document })) });

    const detail = await screen.findByRole('article', { name: 'Undervaluation' });
    expect(within(detail).getByRole('row', { name: /Colour.*colour.*Optional/ })).toBeInTheDocument();
    expect(detail).toHaveTextContent('line.colour (sideways)');
    expect(detail).toHaveTextContent('Colour ← takes $tint');
    expect(detail).toHaveTextContent('Infraction, critical');
  });

  it('says so when no version is in force yet', async () => {
    renderAt('/findings', { api: fakeApi({ 'GET /v1/taxonomies': ok([]) }) });

    expect(await screen.findByRole('heading', { name: 'No findings list is in force yet' })).toBeInTheDocument();
  });

  it('selecting a type adds to the history, so the back button returns to the list', async () => {
    const { router } = renderAt('/findings', { api: api() });

    await userEvent.click(await screen.findByRole('link', { name: /VAL\.002/ }));
    await screen.findByRole('article', { name: 'Overvaluation' });
    await router.navigate(-1);

    expect(await screen.findByText(/Choose a finding type/)).toBeInTheDocument();
  });

  it('explains a failure in plain words, with a reference and a way to retry', async () => {
    renderAt('/findings', {
      api: fakeApi({ 'GET /v1/taxonomies/active': failure(500, 'internal_error'), 'GET /v1/taxonomies': ok([]) }),
    });

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Something went wrong on the server');
    expect(alert).toHaveTextContent('req-test');
    expect(within(alert).getByRole('button', { name: 'Try again' })).toBeInTheDocument();
  });

  it('filters by category, with the number of types in each', async () => {
    renderAt('/findings', { api: api() });

    const rail = await screen.findByRole('navigation', { name: 'Categories' });
    expect(within(rail).getByRole('link', { name: /All categories\s*3/ })).toHaveAttribute('aria-current', 'true');
    await userEvent.click(within(rail).getByRole('link', { name: /Quantity\s*QTY\s*1/ }));

    expect(screen.getByRole('status')).toHaveTextContent('1 finding type');
    expect(screen.getByRole('link', { name: /QTY\.003/ })).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /VAL\.001/ })).not.toBeInTheDocument();
  });

  it('searches labels and keywords in the chosen language, ignoring accents', async () => {
    renderAt('/findings', { api: api(version({ document: EXAMPLE })), lang: 'fr' });

    await userEvent.type(await screen.findByRole('searchbox', { name: 'Rechercher' }), 'surevaluation');

    expect(screen.getByRole('status')).toHaveTextContent('1 type correspond à « surevaluation »');
    expect(screen.getByRole('link', { name: /VAL\.002\s*Surévaluation/ })).toBeInTheDocument();
  });

  it('shows everything about a type: fields, report wording, corrections, conflicts and reference', async () => {
    renderAt('/findings?type=VAL.001', { api: api() });

    const detail = await screen.findByRole('article', { name: 'Undervaluation' });
    const fields = within(detail).getByRole('table');
    expect(within(fields).getByRole('row', { name: /Affected line.*Line number.*Required/ })).toBeInTheDocument();
    expect(within(fields).getByRole('row', { name: /Comment.*Long text.*Optional/ })).toBeInTheDocument();
    expect(within(detail).getByText('Declared value', { selector: '.placeholder-chip' })).toBeInTheDocument();
    expect(detail).toHaveTextContent('the customs value of a line, upwards');
    expect(detail).toHaveTextContent('Value found ← takes the value found');
    expect(within(detail).getByRole('link', { name: /VAL\.002 Overvaluation/ })).toBeInTheDocument();
    expect(detail).toHaveTextContent('on the same line');
    expect(detail).toHaveTextContent('To verify');
    expect(detail).toHaveTextContent('Infraction, high severity');
  });

  it('shows taxonomy content in French when the console is in French', async () => {
    renderAt('/findings?type=QTY.003', { api: api(), lang: 'fr' });

    const detail = await screen.findByRole('article', { name: 'Marchandises non déclarées' });
    expect(detail).toHaveTextContent('la déclaration en ajoutant un article');
    expect(within(detail).getByText('pièces')).toBeInTheDocument();
  });

  it('points a second administrator to a draft waiting for them, but not its author', async () => {
    const list = [summary({ version: 2, status: 'draft', reviewed_by: null, reviewed_at: null }), summary()];

    renderAt('/findings', { api: api(version(), list), session: ADMIN_B });
    expect(await screen.findByRole('link', { name: 'Review version 2' })).toBeInTheDocument();
  });

  it('does not point the author to their own draft', async () => {
    const list = [summary({ version: 2, status: 'draft', reviewed_by: null, reviewed_at: null }), summary()];

    renderAt('/findings', { api: api(version(), list), session: ADMIN_A });
    await screen.findByLabelText('About the version in force');
    expect(screen.queryByRole('link', { name: 'Review version 2' })).not.toBeInTheDocument();
  });
});

describe('navigation by role', () => {
  it('offers an officer their home, and the findings list with its versions', async () => {
    renderAt('/findings', { api: api(), session: OFFICER });

    const nav = await screen.findByRole('navigation', { name: 'Main' });
    expect(within(nav).getAllByRole('link').map((link) => link.textContent)).toEqual(['Home', 'Findings list', 'Versions']);
    expect(screen.getByText('Officer')).toBeInTheDocument();
  });

  it('offers an administrator the versions too', async () => {
    renderAt('/findings', { api: api(), session: ADMIN_B });

    const nav = await screen.findByRole('navigation', { name: 'Main' });
    expect(within(nav).getAllByRole('link').map((link) => link.textContent)).toEqual(['Findings list', 'Versions']);
  });

  it('signs out and returns to the sign-in page', async () => {
    renderAt('/findings', { api: api(), session: ADMIN_B });

    await userEvent.click(await screen.findByRole('button', { name: 'Sign out' }));

    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Sign in to the console');
    expect(window.sessionStorage.getItem('portorium.session')).toBeNull();
  });
});
