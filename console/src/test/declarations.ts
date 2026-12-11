import type { components } from '../api/schema';
import type { Line, Snapshot } from '../lib/declaration';

/** Builders for declarations, decisions and inspections, after tests/factories.py. */

type Schemas = components['schemas'];
export type DeclarationOut = Schemas['DeclarationOut'];
export type DeclarationSummary = Schemas['DeclarationSummary'];
export type Instruction = Schemas['Instruction'];
export type WorkItem = Schemas['WorkItem'];
export type RuleReason = Schemas['SeenRuleReason'];

export const DECIDED_AT = '2026-12-10T09:02:00Z';
export const RANKS = {
  green: { rank: 0, highest: 2 },
  orange: { rank: 1, highest: 2 },
  red: { rank: 2, highest: 2 },
} as const;

export function line(lineNo = 1, overrides: Partial<Line> = {}): Line {
  return {
    line_no: lineNo,
    hs_code: '64039900',
    description: 'Leather footwear',
    customs_value: '12000',
    gross_weight_kg: '480',
    origin_country: 'VN',
    quantity: '960',
    unit: 'pair',
    ...overrides,
  };
}

export function snapshot(overrides: Partial<Snapshot> = {}): Snapshot {
  return {
    declaration_id: 'DEV-2026-000302',
    version: 1,
    office: 'OFF-01',
    flow: 'import',
    regime_code: 'IM4',
    registered_at: '2026-12-10T08:40:00Z',
    importer: { id: 'IMP-0042', name: 'Harbour Trading Ltd', registered_on: '2014-05-12' },
    declarant: { id: 'DCL-0007', name: 'Quayside Customs Brokers' },
    exporter: { name: 'Pacific Export Co' },
    currency: 'USD',
    fob_value: '11040',
    cif_value: '12000',
    container_ids: ['MSCU0000302'],
    line_items: [line(1)],
    documents: [{ kind: 'invoice', number: 'INV-302', date: '2026-11-20', reference: 'https://files.example/inv-302.pdf' }],
    ...overrides,
  };
}

export function ruleReason(overrides: Partial<RuleReason> = {}): RuleReason {
  return {
    kind: 'rule',
    rule_id: 'R-FOOTWEAR',
    version: 1,
    title: 'Footwear, chapter 64',
    triggers: [{ field: 'hs.chapter', op: 'equals', expected: '64', actual: '64' }],
    key: 'rule:R-FOOTWEAR@1',
    from_version: 1,
    ...overrides,
  };
}

export function instruction(overrides: Partial<Instruction> = {}): Instruction {
  return {
    id: 'decision-302',
    declaration_id: 'DEV-2026-000302',
    declaration_version: 1,
    decided_at: DECIDED_AT,
    channel: 'orange',
    control_type: 'documentary',
    reasons: [ruleReason()],
    services_unavailable: [],
    channel_rank: RANKS.orange,
    ...overrides,
  };
}

/** An officer's read of a declaration waiting for an inspection. */
export function declarationOut(overrides: Partial<DeclarationOut> = {}): DeclarationOut {
  const shown = overrides.instruction === undefined ? instruction() : overrides.instruction;
  const source = shown ?? instruction();
  const decision = {
    id: source.id,
    declaration_id: source.declaration_id,
    declaration_version: source.declaration_version,
    decided_at: source.decided_at,
    channel: source.channel,
    control_type: source.control_type,
    reasons: source.reasons,
    services_unavailable: source.services_unavailable,
  };
  return {
    declaration_id: 'DEV-2026-000302',
    office: 'OFF-01',
    latest_version: 1,
    view: 'officer',
    declaration: snapshot() as unknown as Record<string, unknown>,
    instruction: shown,
    versions: [{ version: 1, decided_at: DECIDED_AT, channel_rank: RANKS.orange, decision }],
    inspection: {
      status: 'waiting',
      waiting_since: DECIDED_AT,
      inspection_id: null,
      owner: null,
      report_id: null,
      declaration_version: null,
    },
    ...overrides,
  };
}

export function summary(overrides: Partial<DeclarationSummary> = {}): DeclarationSummary {
  return {
    declaration_id: 'DEV-2026-000302',
    latest_version: 1,
    decided_at: DECIDED_AT,
    office: 'OFF-01',
    channel: 'orange',
    control_type: 'documentary',
    channel_rank: RANKS.orange,
    inspection_status: 'waiting',
    ...overrides,
  };
}

export function workItem(overrides: Partial<WorkItem> = {}): WorkItem {
  return {
    declaration_id: 'DEV-2026-000302',
    declaration_version: 1,
    decision_id: 'decision-302',
    office: 'OFF-01',
    decided_at: DECIDED_AT,
    waiting_since: DECIDED_AT,
    channel: 'orange',
    control_type: 'documentary',
    channel_rank: RANKS.orange,
    inspection: null,
    ...overrides,
  };
}

/** The active settings, with English and French words for the seed's channels and controls. */
export function activeSettings() {
  const words = (en: string, fr: string) => ({ en, fr });
  return {
    version: 1,
    status: 'active',
    created_by: 'admin-a',
    created_at: '2026-12-10T08:00:00Z',
    reviewed_by: 'admin-b',
    reviewed_at: '2026-12-10T08:05:00Z',
    review_comment: null,
    document_sha256: 'a'.repeat(64),
    policy_version: 1,
    warnings: [],
    document: {
      languages: { enabled: ['en', 'fr'], default: 'en' },
      report_language: 'en',
      labels: {
        channels: {
          green: { name: words('Green channel', 'Circuit vert'), instruction: words('Release the goods without inspection', 'Accordez la mainlevée sans contrôle') },
          orange: { name: words('Orange channel', 'Circuit orange'), instruction: words('Check the documents before release', 'Contrôlez les documents avant la mainlevée') },
          red: { name: words('Red channel', 'Circuit rouge'), instruction: words('Examine the goods before release', 'Examinez les marchandises avant la mainlevée') },
        },
        control_types: {
          none: { name: words('No control', 'Aucun contrôle'), instruction: words('No inspection is required', "Aucun contrôle n'est requis") },
          documentary: {
            name: words('Documentary control', 'Contrôle documentaire'),
            instruction: words('Check the declaration against its supporting documents', "Contrôlez la déclaration au regard des documents d'accompagnement"),
          },
          physical: { name: words('Physical examination', 'Visite physique'), instruction: words('Examine the goods', 'Procédez à la visite des marchandises') },
        },
      },
      control_types: {},
    },
  };
}

export function plugin(id = 'dev-valuation', name = 'Valuation check') {
  return {
    id,
    manifest: { id, name, version: '0.1.0', kind: 'signal_provider', base_url: `http://${id}.test`, signals: ['score'] },
    enabled: true,
    registered_by: 'admin-a',
    registered_at: DECIDED_AT,
    updated_at: DECIDED_AT,
  };
}
