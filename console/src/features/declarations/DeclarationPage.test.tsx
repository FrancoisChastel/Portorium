import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { Session } from '../../auth/session';
import {
  activeSettings,
  declarationOut,
  instruction,
  line,
  plugin,
  RANKS,
  ruleReason,
  snapshot,
  type DeclarationOut,
} from '../../test/declarations';
import { fakeApi, failure, ok, OFFICER, renderAt, session, type Handler } from '../../test/render-fixtures';

const AUDITOR = session('auditor-e', 'auditor', 'E. Dubois');
const PATH = '/declarations/DEV-2026-000302';

const NEW_IMPORTER = ruleReason({
  rule_id: 'R-CARS',
  title: 'Passenger cars imported by a new importer',
  triggers: [
    { field: 'hs.chapter', op: 'equals', expected: '87', actual: '87' },
    { field: 'importer.age_months', op: 'less_than', expected: 6, actual: 3 },
  ],
});

function api(read: DeclarationOut, handlers: Record<string, Handler> = {}) {
  return fakeApi({
    'GET /v1/declarations/DEV-2026-000302': ok(read),
    'GET /v1/settings/active': ok(activeSettings()),
    'GET /v1/plugins': ok([plugin('dev-valuation', 'Valuation check')]),
    ...handlers,
  });
}

function render(read: DeclarationOut, who: Session = OFFICER, handlers: Record<string, Handler> = {}) {
  const fake = api(read, handlers);
  return { fake, ...renderAt(PATH, { api: fake, session: who }) };
}

describe('the declaration page, for an officer', () => {
  it('leads with what to do, in the deployment words, with the channel named beside its colour', async () => {
    render(declarationOut());

    const banner = await screen.findByRole('region', { name: 'Check the declaration against its supporting documents' });
    expect(banner).toHaveTextContent('Orange channel');
    expect(banner).toHaveTextContent('Documentary control');
    expect(banner).toHaveTextContent('1 point to check');
    expect(banner).toHaveClass('instruction--raised');
  });

  it('says each point to check in plain words, codes second, and marks it where the declaration says it', async () => {
    const read = declarationOut({
      instruction: instruction({
        channel: 'red',
        control_type: 'physical',
        channel_rank: RANKS.red,
        reasons: [
          NEW_IMPORTER,
          { kind: 'signal', signal: 'dev-valuation.score', plugin_id: 'dev-valuation', score: 0.82, key: 'signal:dev-valuation.score', from_version: 1 },
        ],
      }),
      declaration: snapshot({ line_items: [line(1, { hs_code: '87032319', customs_value: '18000' }), line(2)] }) as never,
    });
    render(read);

    const check = await screen.findByRole('region', { name: 'What to check' });
    const points = within(check).getAllByRole('listitem').filter((item) => item.classList.contains('point'));
    expect(points).toHaveLength(2);
    expect(points[0]).toHaveTextContent('Point 1');
    expect(points[0]).toHaveTextContent('Passenger cars imported by a new importer');
    expect(points[0]).toHaveTextContent('Months since the importer was registered: 3. The rule looks for less than 6.');
    expect(points[0]).toHaveTextContent('importer.age_months');
    expect(points[1]).toHaveTextContent('Valuation check flags this declaration');
    expect(points[1]).toHaveTextContent('It gives it a score of 82 out of 100.');

    const form = screen.getByRole('region', { name: 'The declaration' });
    expect(within(form).getByText('Importer').closest('.box')).toHaveClass('box--marked');
    expect(within(form).getByText('(points to check: 1)', { selector: '.box__label *' })).toBeInTheDocument();
    const mainLine = within(form).getByRole('row', { name: /^1 / });
    expect(within(mainLine).getByText('87032319').closest('td')).toHaveClass('cell--marked');
    expect(within(form).getByRole('row', { name: /^2 / }).querySelector('.cell--marked')).toBeNull();
  });

  it('says a condition on another rule in plain words, and each rule with its rule version', async () => {
    const reason = ruleReason({
      triggers: [
        { field: 'rule:R-BASE', op: 'fired', expected: true, actual: 'true' },
        { field: 'rule:R-TRUSTED', op: 'not_fired', expected: true, actual: 'false' },
        { field: 'lines.hs_codes', op: 'contains', expected: '8703', actual: ['87032390', '61091000'] },
      ],
    });
    render(declarationOut({ instruction: instruction({ reasons: [reason] }) }));

    const check = await screen.findByRole('region', { name: 'What to check' });
    expect(check).toHaveTextContent('Another rule, R-BASE, fired on this declaration.');
    expect(check).toHaveTextContent('Another rule, R-TRUSTED, did not fire on this declaration.');
    expect(check).toHaveTextContent('The rule looks for 8703 among these values.');
    expect(check).toHaveTextContent('Rule R-FOOTWEAR, rule version 1');
    expect(check).not.toHaveTextContent(/fired true|: true/);
  });

  it('says a standing control lasts until the report is signed, as ADR 0015 has it', async () => {
    const read = declarationOut({
      instruction: instruction({ reasons: [ruleReason(), { kind: 'standing', since_version: 1, key: 'standing:1', from_version: 1 }] }),
    });
    render(read);

    const check = await screen.findByRole('region', { name: 'What to check' });
    expect(check).toHaveTextContent("it stands until the inspection's report is signed.");
    expect(check).not.toHaveTextContent('Only an officer can lift it');
  });

  it("gives the declaration's own country of origin apart from the exporter", async () => {
    render(declarationOut({ declaration: snapshot({ origin_country: 'VN' }) as never }));

    const form = await screen.findByRole('region', { name: 'The declaration' });
    const exporter = within(form).getByText('Exporter').closest('.box');
    expect(exporter).not.toHaveTextContent(/origin/i);
    expect(within(form).getByText('Country of origin, declared').closest('.box')).toHaveTextContent('VN');
  });

  it('shows a rule that tests the same field twice without confusing its conditions', async () => {
    const errors = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    const reason = ruleReason({
      triggers: [
        { field: 'hs.code', op: 'starts_with', expected: '87', actual: '87032390' },
        { field: 'hs.code', op: 'starts_with', expected: '8703', actual: '87032390' },
      ],
    });
    render(declarationOut({ instruction: instruction({ reasons: [reason] }) }));

    const check = await screen.findByRole('region', { name: 'What to check' });
    expect(within(check).getAllByText(/The rule looks for a value starting with/)).toHaveLength(2);
    expect(errors.mock.calls.flat().join(' ')).not.toMatch(/same key/);
  });

  it("marks a label the settings give in another language than the reader's", async () => {
    const settings = activeSettings();
    const document = {
      ...settings.document,
      labels: {
        ...settings.document.labels,
        channels: { orange: { name: { en: 'Orange channel' }, instruction: { en: 'Check the documents before release' } } },
      },
    };
    renderAt(PATH, {
      api: api(declarationOut(), { 'GET /v1/settings/active': ok({ ...settings, document }) }),
      session: OFFICER,
      lang: 'fr',
    });

    const name = await screen.findAllByText('Orange channel');
    expect(name[0]).toHaveAttribute('lang', 'en');
    expect(screen.getAllByText('Contrôle documentaire')[0]).not.toHaveAttribute('lang');
  });

  it('says which version a point comes from, and marks only the points of the version shown', async () => {
    const read = declarationOut({
      latest_version: 2,
      instruction: instruction({
        channel: 'red',
        control_type: 'physical',
        channel_rank: RANKS.red,
        reasons: [NEW_IMPORTER, { kind: 'standing', since_version: 1, key: 'standing:1', from_version: 2 }],
      }),
    });
    render(read);

    const check = await screen.findByRole('region', { name: 'What to check' });
    const point = within(check).getAllByRole('listitem').find((item) => item.classList.contains('point'));
    expect(point).toHaveTextContent('From version 1');
    expect(check).toHaveTextContent(
      "Points from version 1 describe that version: their values are version 1's, while the declaration shown is version 2.",
    );
    const form = screen.getByRole('region', { name: 'The declaration' });
    expect(form.querySelector('.box--marked, .cell--marked')).toBeNull();
  });

  it('says on which version the report was signed', async () => {
    const read = declarationOut({
      inspection: { status: 'signed', waiting_since: null, inspection_id: null, owner: null, report_id: 'report-1', declaration_version: 1 },
    });
    render(read);

    const panel = await screen.findByRole('region', { name: 'Inspection' });
    expect(panel).toHaveTextContent('Report signed on version 1.');
    expect(panel).not.toHaveTextContent(/Inspected\.|can no longer change/);
  });

  it('never shows how the decision was made: no outcome before selection and no draw', async () => {
    render(declarationOut());

    await screen.findByRole('region', { name: 'What to check' });
    expect(screen.queryByRole('region', { name: 'How the decision was made' })).not.toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/random|draw|baseline|without random selection/i);
  });

  it('says to inspect as usual when no point is given, and nothing more', async () => {
    render(declarationOut({ instruction: instruction({ reasons: [] }) }));

    const check = await screen.findByRole('region', { name: 'What to check' });
    expect(check).toHaveTextContent('No particular point to check. Inspect as usual');
    expect(within(check).queryByRole('list')).not.toBeInTheDocument();
  });

  it('says a control stands since an earlier version, and which services did not answer', async () => {
    const read = declarationOut({
      instruction: instruction({
        reasons: [ruleReason(), { kind: 'standing', since_version: 1, key: 'standing:1', from_version: 1 }],
        services_unavailable: ['dev-valuation'],
      }),
    });
    render(read);

    const check = await screen.findByRole('region', { name: 'What to check' });
    expect(check).toHaveTextContent('Control stands since version 1.');
    expect(check).toHaveTextContent('Valuation check did not answer. The decision was made without it.');
    expect(within(check).getAllByRole('listitem').filter((item) => item.classList.contains('point'))).toHaveLength(1);
  });

  it('shows the declaration like the form: parties, totals worked out, lines and documents', async () => {
    render(declarationOut());

    const form = await screen.findByRole('region', { name: 'The declaration' });
    expect(form).toHaveTextContent('Harbour Trading Ltd');
    expect(form).toHaveTextContent('Quayside Customs Brokers');
    expect(form).toHaveTextContent('12,000.00 USD');
    expect(form).toHaveTextContent('25.00 USD');
    expect(within(form).getByRole('table', { name: 'Goods, line by line' })).toBeInTheDocument();
    expect(form).toHaveTextContent('Commercial invoice');
    expect(form).toHaveTextContent('INV-302');
  });

  it('makes inspecting a declaration the officer looked up the main action', async () => {
    render(declarationOut());

    expect(await screen.findByRole('button', { name: 'Inspect this declaration' })).toHaveClass('button--primary');
    expect(screen.getByRole('region', { name: 'Inspection' })).toHaveTextContent('serves the oldest declaration first');
  });

  it('keeps "start next" first for a declaration picked from the waiting list', async () => {
    renderAt({ pathname: PATH, state: { via: 'waiting-list' } }, { api: api(declarationOut()), session: OFFICER });

    expect(await screen.findByRole('button', { name: 'Inspect this declaration' })).toHaveClass('button--secondary');
    expect(screen.getByRole('link', { name: 'Back to Start next' })).toHaveAttribute('href', '/');
  });

  it('does not press an inspection where the instruction is to release the goods', async () => {
    const read = declarationOut({
      instruction: instruction({ channel: 'green', control_type: 'none', channel_rank: RANKS.green, reasons: [] }),
      inspection: { status: 'none', waiting_since: null, inspection_id: null, owner: null, report_id: null, declaration_version: null },
    });
    render(read);

    const banner = await screen.findByRole('region', { name: 'Release the goods without inspection' });
    expect(within(banner).getByRole('button', { name: 'Inspect this declaration' })).toHaveClass('button--secondary');
    const panel = screen.getByRole('region', { name: 'Inspection' });
    expect(panel).toHaveTextContent('If you inspect it anyway, you will be asked why.');
    expect(panel).not.toHaveTextContent('Start next');
  });

  it('says what was asked, not what to do, once the report is signed', async () => {
    const read = declarationOut({
      inspection: { status: 'signed', waiting_since: null, inspection_id: null, owner: null, report_id: 'report-1', declaration_version: 1 },
    });
    render(read);

    const banner = await screen.findByRole('region', { name: 'Check the declaration against its supporting documents' });
    expect(banner).toHaveTextContent('What was asked');
    expect(banner).not.toHaveTextContent('What to do');
    expect(within(banner).queryByRole('button')).not.toBeInTheDocument();
  });

  it('opens the declaration directly only with a reason, and lands on the inspection', async () => {
    const opened = { id: 'inspection-9' };
    const { fake, router } = render(declarationOut(), OFFICER, {
      'POST /v1/decisions/decision-302/inspection': ok(opened, 201),
      'GET /v1/inspections/inspection-9': failure(404, 'not_found'),
    });

    const trigger = await screen.findByRole('button', { name: 'Inspect this declaration' });
    await userEvent.click(trigger);
    const dialog = screen.getByRole('dialog', { name: 'Inspect DEV-2026-000302 now?' });
    expect(within(dialog).getByRole('radio', { name: 'The declarant is here' })).toHaveFocus();

    await userEvent.click(within(dialog).getByRole('button', { name: /Start the inspection/ }));
    expect(within(dialog).getByRole('alert')).toHaveTextContent('Choose a reason.');
    expect(within(dialog).getByRole('radio', { name: 'The declarant is here' })).toHaveFocus();

    await userEvent.click(within(dialog).getByRole('radio', { name: 'Another reason' }));
    await userEvent.click(within(dialog).getByRole('button', { name: /Start the inspection/ }));
    expect(within(dialog).getByRole('alert')).toHaveTextContent('Write the reason in a few words.');
    expect(within(dialog).getByRole('textbox', { name: 'Say why' })).toHaveFocus();

    await userEvent.type(within(dialog).getByRole('textbox', { name: 'Say why' }), 'Seal broken on arrival');
    await userEvent.click(within(dialog).getByRole('button', { name: /Start the inspection/ }));

    await screen.findByRole('heading', { level: 1, name: 'Inspection' });
    const sent = fake.requests.find((request) => request.method === 'POST');
    expect(await sent?.json()).toEqual({ reason: 'other', note: 'Seal broken on arrival' });
    expect(router.state.location.pathname).toBe('/inspections/inspection-9');
  });

  it('sends no note written for another reason once a listed reason is chosen', async () => {
    const { fake } = render(declarationOut(), OFFICER, {
      'POST /v1/decisions/decision-302/inspection': ok({ id: 'inspection-9' }, 201),
      'GET /v1/inspections/inspection-9': failure(404, 'not_found'),
    });

    await userEvent.click(await screen.findByRole('button', { name: 'Inspect this declaration' }));
    await userEvent.click(screen.getByRole('radio', { name: 'Another reason' }));
    await userEvent.type(screen.getByRole('textbox', { name: 'Say why' }), 'Written first');
    await userEvent.click(screen.getByRole('radio', { name: /The goods are urgent/ }));
    await userEvent.click(screen.getByRole('button', { name: /Start the inspection/ }));

    await screen.findByRole('heading', { level: 1, name: 'Inspection' });
    const sent = fake.requests.find((request) => request.method === 'POST');
    expect(await sent?.json()).toEqual({ reason: 'urgent_cargo', note: null });
  });

  it('closes the dialog on cancel and gives the focus back to the button', async () => {
    render(declarationOut());

    const trigger = await screen.findByRole('button', { name: 'Inspect this declaration' });
    await userEvent.click(trigger);
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }));

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });

  it('says plainly when someone else opened it first', async () => {
    render(declarationOut(), OFFICER, { 'POST /v1/decisions/decision-302/inspection': failure(409, 'inspection_exists') });

    await userEvent.click(await screen.findByRole('button', { name: 'Inspect this declaration' }));
    await userEvent.click(screen.getByRole('radio', { name: 'The declarant is here' }));
    await userEvent.click(screen.getByRole('button', { name: /Start the inspection/ }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Someone has just started inspecting this declaration.');
  });

  it("resumes the officer's own paused inspection", async () => {
    const read = declarationOut({
      inspection: { status: 'paused', waiting_since: null, inspection_id: 'inspection-5', owner: 'officer-m', report_id: null, declaration_version: 1 },
    });
    const { fake, router } = render(read, OFFICER, {
      'GET /v1/inspections/inspection-5': ok({ id: 'inspection-5', sequence: 7 }),
      'POST /v1/inspections/inspection-5/resume': ok({ id: 'inspection-5', sequence: 8 }),
    });

    await userEvent.click(await screen.findByRole('button', { name: 'Resume the inspection' }));

    await screen.findByRole('heading', { level: 1 });
    const resumed = fake.requests.find((request) => request.method === 'POST');
    expect(await resumed?.json()).toEqual({ expected_sequence: 7 });
    expect(router.state.location.pathname).toBe('/inspections/inspection-5');
  });

  it("offers nothing on another officer's inspection, and says whose it is", async () => {
    const read = declarationOut({
      inspection: { status: 'open', waiting_since: null, inspection_id: 'inspection-5', owner: 'officer-n', report_id: null, declaration_version: 1 },
    });
    render(read);

    const panel = await screen.findByRole('region', { name: 'Inspection' });
    expect(panel).toHaveTextContent('N. Petrov is inspecting it, on version 1.');
    expect(screen.queryByRole('button', { name: /Inspect|Resume/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Continue the inspection' })).not.toBeInTheDocument();
  });

  it('says plainly when the number is unknown, or at another office', async () => {
    renderAt('/declarations/NOPE-1', {
      api: fakeApi({ 'GET /v1/declarations/NOPE-1': failure(404, 'not_found') }),
      session: OFFICER,
    });

    expect(await screen.findByRole('alert')).toHaveTextContent('No declaration has this number');
  });

  it.each(['/declarations/NBO/2026/17', '/declarations/NBO%2F2026%2F17'])(
    'reads a number with slashes, at %s',
    async (path) => {
      const fake = fakeApi({ 'GET /v1/declarations/NBO%2F2026%2F17': ok(declarationOut({ declaration_id: 'NBO/2026/17' })) });
      renderAt(path, { api: fake, session: OFFICER });

      expect(await screen.findByRole('heading', { level: 1, name: /NBO\/2026\/17/ })).toBeInTheDocument();
    },
  );

  it('is in French, with customs words, for a French reader', async () => {
    renderAt(PATH, { api: api(declarationOut()), session: OFFICER, lang: 'fr' });

    expect(await screen.findByRole('region', { name: 'Points à vérifier' })).toBeInTheDocument();
    expect(screen.getByRole('region', { name: "Contrôlez la déclaration au regard des documents d'accompagnement" })).toHaveTextContent(
      'Circuit orange',
    );
    expect(screen.getByRole('table', { name: 'Marchandises, article par article' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Contrôler cette déclaration' })).toBeInTheDocument();
  });
});

describe('the declaration page, for an auditor', () => {
  const full = {
    id: 'decision-302',
    declaration_id: 'DEV-2026-000302',
    declaration_version: 1,
    declaration: snapshot(),
    policy_version: 1,
    channel: 'orange',
    control_type: 'documentary',
    baseline_channel: 'green',
    baseline_control_type: 'none',
    result: {
      outcome: { channel: 'orange', control_type: 'documentary' },
      baseline: { channel: 'green', control_type: 'none' },
      basis: { layer: 'default', rule_ids: [], signals: [] },
      random: { selected: true, seed_id: 'dev-seed', segment: 'OFF-01:import', rate: 0.02, draw: 0.0113 },
      rule_hits: [],
      signals: {},
      unavailable_signals: [],
      warnings: [],
    },
    evaluated_rules: [],
    plugin_calls: [{ plugin_id: 'dev-valuation', plugin_version: '0.1.0', status: 'timeout', duration_ms: 500 }],
    seed_id: 'dev-seed',
    engine_version: '0.2.0.dev0',
    decided_at: '2026-12-10T09:02:00Z',
    requested_by: 'connector-1',
  };

  it('shows how the decision was made, the draw included, honestly', async () => {
    const read = declarationOut({
      view: 'full',
      instruction: instruction({ reasons: [] }),
      versions: [{ version: 1, decided_at: '2026-12-10T09:02:00Z', channel_rank: RANKS.orange, decision: full }],
      inspection: { status: 'waiting', waiting_since: '2026-12-10T09:02:00Z', inspection_id: null, owner: null, report_id: null, declaration_version: null },
    });
    render(read, AUDITOR);

    const details = await screen.findByRole('region', { name: 'How the decision was made' });
    expect(details).toHaveTextContent('Picked for a random checkYes');
    expect(details).toHaveTextContent(
      'Without random selectionGreen channel · No control set by the default outcome: nothing called for more',
    );
    expect(details).not.toHaveTextContent('Decided by');
    expect(details).toHaveTextContent('against a rate of 2% in segment OFF-01:import');
    expect(details).toHaveTextContent('Valuation check');
    expect(details).toHaveTextContent('no answer (timeout)');
    expect(screen.queryByRole('button', { name: 'Inspect this declaration' })).not.toBeInTheDocument();
    const crumbs = screen.getByRole('navigation', { name: 'Breadcrumb' });
    expect(within(crumbs).getByRole('link')).toHaveAttribute('href', '/findings');
    const banner = screen.getByRole('region', { name: 'Check the declaration against its supporting documents' });
    expect(banner).toHaveTextContent('Outcome');
    expect(banner).not.toHaveTextContent('What to do');
  });
});

describe('the declaration page, for an auditor, on a held version', () => {
  it("gives the control it stands at apart from its own outcome and what set that", async () => {
    const result = {
      outcome: { channel: 'red', control_type: 'physical' },
      baseline: { channel: 'green', control_type: 'none' },
      basis: { layer: 'default', rule_ids: [], signals: [] },
      random: { selected: false, seed_id: 'dev-seed', segment: 'OFF-01:import', rate: 0.02, draw: 0.41 },
      rule_hits: [],
      signals: {},
      unavailable_signals: [],
      warnings: [],
      unheld: { channel: 'green', control_type: 'none' },
      standing: { since_version: 1, channel: 'red', control_type: 'physical', warnings: [] },
    };
    const decision = {
      id: 'decision-2',
      declaration_id: 'DEV-2026-000302',
      declaration_version: 2,
      declaration: snapshot(),
      policy_version: 1,
      channel: 'red',
      control_type: 'physical',
      baseline_channel: 'green',
      baseline_control_type: 'none',
      result,
      evaluated_rules: [],
      plugin_calls: [],
      seed_id: 'dev-seed',
      engine_version: '0.2.0.dev0',
      decided_at: '2026-12-10T09:12:00Z',
      requested_by: 'connector-1',
    };
    const read = declarationOut({
      view: 'full',
      latest_version: 2,
      instruction: instruction({ channel: 'red', control_type: 'physical', channel_rank: RANKS.red, reasons: [] }),
      versions: [{ version: 2, decided_at: '2026-12-10T09:12:00Z', channel_rank: RANKS.red, decision }],
    });
    render(read, AUDITOR);

    const details = await screen.findByRole('region', { name: 'How the decision was made' });
    expect(details).toHaveTextContent('OutcomeRed channel · Physical examination Raised to the control given to version 1, which stands.');
    expect(details).toHaveTextContent('Its own outcome, before the standingGreen channel · No control');
    expect(details).toHaveTextContent('Its own outcome without random selectionGreen channel · No control set by the default outcome');
    expect(details).toHaveTextContent('Rules that firedNone');
  });
});

describe('the declaration page, when the words cannot be read', () => {
  it('shows the codes, and asks for the words once only', async () => {
    const fake = fakeApi({
      'GET /v1/declarations/DEV-2026-000302': ok(declarationOut()),
      'GET /v1/settings/active': failure(503, 'unavailable'),
      'GET /v1/plugins': failure(503, 'unavailable'),
    });
    renderAt(PATH, { api: fake, session: OFFICER });

    expect(await screen.findByRole('region', { name: 'orange · documentary' })).toBeInTheDocument();
    const asked = fake.requests.filter((request) => /settings|plugins/.test(request.url));
    expect(asked).toHaveLength(2);
  });
});
