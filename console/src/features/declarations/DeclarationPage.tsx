import { Link, useParams } from 'react-router';
import { ApiProblem } from '../../api/problems';
import { useCan } from '../../auth/SessionProvider';
import { PageHeading } from '../../components/ui/PageHeading';
import { Loading, ProblemView } from '../../components/ui/StateViews';
import { formatDateTime, isMessageKey, type MessageKey } from '../../i18n/catalogue';
import { useI18n } from '../../i18n/I18nProvider';
import { snapshotOf, type Snapshot } from '../../lib/declaration';
import { marksOf, pointsToCheck } from '../../lib/reasons';
import { DecisionDetails } from './DecisionDetails';
import { DeclarationForm } from './DeclarationForm';
import { InspectionAction, InspectionPanel } from './InspectionPanel';
import { InstructionBanner } from './InstructionBanner';
import { useWords } from '../labels/queries';
import { useDeclaration } from './queries';
import type { DeclarationRead } from './types';
import { VersionTimeline } from './VersionTimeline';
import { WhatToCheck } from './WhatToCheck';
import './declaration.css';

/** The declaration at the centre: what to do, why, the declaration itself and its history. */
export function DeclarationPage() {
  const { t } = useI18n();
  const id = useParams()['*'] ?? '';
  const declaration = useDeclaration(id);
  const words = useWords();

  if (declaration.isPending || !words.ready) {
    return (
      <div className="page">
        <title>{`${id} · Portorium`}</title>
        <Loading label={t('declaration.loading')} />
      </div>
    );
  }
  const snapshot = declaration.isSuccess ? snapshotOf(declaration.data.declaration) : null;
  if (declaration.isError || !snapshot) {
    const missing = declaration.error instanceof ApiProblem && declaration.error.status === 404;
    return (
      <div className="page page--narrow">
        <title>{`${id} · Portorium`}</title>
        <Crumbs id={id} />
        <PageHeading>{t('declaration.title', { id })}</PageHeading>
        <ProblemView
          error={declaration.error}
          onRetry={() => void declaration.refetch()}
          {...(missing ? { message: t('declaration.missing') } : {})}
          {...(!declaration.isError ? { message: t('declaration.unreadable') } : {})}
        />
      </div>
    );
  }
  return <DeclarationView read={declaration.data} snapshot={snapshot} />;
}

/** Back to the person's own home: an officer's work, the findings list for anyone else. */
function Crumbs({ id }: { id: string }) {
  const { t } = useI18n();
  const isOfficer = useCan('outcomes:record');
  return (
    <nav className="crumbs" aria-label={t('crumbs.label')}>
      <ol>
        <li>{isOfficer ? <Link to="/">{t('nav.home')}</Link> : <Link to="/findings">{t('nav.findings')}</Link>}</li>
        <li aria-current="page" className="mono">
          {id}
        </li>
      </ol>
    </nav>
  );
}

/** What the banner is to this reader: what to do, what was asked once done, or the outcome. */
function bannerLabel(read: DeclarationRead): MessageKey {
  if (read.view !== 'officer') {
    return 'instruction.outcome';
  }
  return read.inspection?.status === 'signed' ? 'instruction.asked' : 'instruction.label';
}

function DeclarationView({ read, snapshot }: { read: DeclarationRead; snapshot: Snapshot }) {
  const { t, tp, lang } = useI18n();
  const check = pointsToCheck(read.instruction?.reasons ?? []);
  const marks = marksOf(check.points, read.latest_version);
  const flowKey = `flow.${snapshot.flow}`;
  return (
    <div className="page declaration-page">
      <title>{`${read.declaration_id} · Portorium`}</title>
      <Crumbs id={read.declaration_id} />
      <header className="declaration-head">
        <div>
          <PageHeading>
            <span className="declaration-head__kind">{t('declaration.heading')}</span>{' '}
            <span className="declaration-head__id">{read.declaration_id}</span>
          </PageHeading>
          <p className="page-sub">
            {t('declaration.sub', {
              flow: isMessageKey(flowKey) ? t(flowKey) : snapshot.flow,
              office: read.office,
              importer: snapshot.importer.name,
              lodged: formatDateTime(lang, snapshot.registered_at),
            })}
          </p>
        </div>
        <p className="version-chip">
          {t('declaration.version', { version: read.latest_version })}
          {read.versions.length > 1 ? <span> · {tp('declaration.versionCount', read.versions.length)}</span> : null}
        </p>
      </header>
      {read.instruction ? (
        <InstructionBanner
          instruction={read.instruction}
          points={check.points.length}
          action={<InspectionAction read={read} />}
          label={bannerLabel(read)}
        />
      ) : null}
      <div className="declaration-layout">
        <div className="declaration-layout__side">
          <WhatToCheck instruction={read.instruction} check={check} shownVersion={read.latest_version} />
          {read.inspection ? <InspectionPanel inspection={read.inspection} /> : null}
          {read.view === 'full' ? <DecisionDetails read={read} /> : null}
        </div>
        <div className="declaration-layout__main">
          <DeclarationForm snapshot={snapshot} marks={marks} />
          <VersionTimeline read={read} />
        </div>
      </div>
    </div>
  );
}
