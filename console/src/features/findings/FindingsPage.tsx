import { Link } from 'react-router';
import { useCan, useSignedIn } from '../../auth/SessionProvider';
import { Facts } from '../../components/ui/Facts';
import { PageHeading } from '../../components/ui/PageHeading';
import { EmptyState, Loading, ProblemView } from '../../components/ui/StateViews';
import { formatDate } from '../../i18n/catalogue';
import { useI18n, useT } from '../../i18n/I18nProvider';
import { documentOf, shortFingerprint, type TaxonomySummary, type TaxonomyVersion } from '../../lib/taxonomy';
import { useActiveTaxonomy, useTaxonomyList } from '../taxonomy/queries';
import { TaxonomyBrowser } from './TaxonomyBrowser';

/** The findings list in force: what an inspection can record. */
export function FindingsPage() {
  const { t } = useI18n();
  const canRead = useCan('outcomes:read');
  return (
    <div className="page">
      <title>{`${t('findings.title')} · Portorium`}</title>
      {canRead ? <ActiveFindings /> : <NoAccess />}
    </div>
  );
}

function NoAccess() {
  const t = useT();
  return (
    <>
      <PageHeading>{t('findings.title')}</PageHeading>
      <p className="page-sub">{t('problem.forbidden')}</p>
    </>
  );
}

function ActiveFindings() {
  const { t } = useI18n();
  const active = useActiveTaxonomy();
  const list = useTaxonomyList();
  const canManage = useCan('taxonomy:write');

  if (active.isPending) {
    return <Loading label={t('findings.loading')} />;
  }
  if (active.isError) {
    return <ProblemView error={active.error} onRetry={() => void active.refetch()} />;
  }
  if (active.data === null) {
    return (
      <>
        <PageHeading>{t('findings.title')}</PageHeading>
        <EmptyState
          title={t('findings.none.title')}
          action={canManage ? <Link to="/versions">{t('findings.none.action')}</Link> : undefined}
        >
          <p>{t('findings.none.body')}</p>
        </EmptyState>
      </>
    );
  }
  const inForce = active.data;
  const summary = list.data?.find((item) => item.version === inForce.version);
  return (
    <>
      <header className="page-header">
        <div>
          <PageHeading>{t('findings.title')}</PageHeading>
          <p className="page-sub">{t('findings.lede', { version: inForce.version })}</p>
        </div>
      </header>
      <AwaitingReview summaries={list.data ?? []} />
      <VersionFacts active={inForce} summary={summary} />
      <TaxonomyBrowser taxonomy={documentOf(inForce)} />
    </>
  );
}

/** Points a second administrator to a draft that waits for them. */
function AwaitingReview({ summaries }: { summaries: readonly TaxonomySummary[] }) {
  const { t } = useI18n();
  const person = useSignedIn();
  const canApprove = useCan('taxonomy:approve');
  const draft = summaries.find((item) => item.status === 'draft' && item.created_by !== person.subject);
  if (!canApprove || !draft) {
    return null;
  }
  return (
    <p className="notice notice--todo page-notice">
      <span>{t('findings.awaiting', { version: draft.version, author: draft.created_by })}</span>
      <Link to={`/versions/${draft.version}`}>{t('findings.awaiting.action', { version: draft.version })}</Link>
    </p>
  );
}

function VersionFacts({ active, summary }: { active: TaxonomyVersion; summary: TaxonomySummary | undefined }) {
  const { t, lang } = useI18n();
  const document = documentOf(active);
  return (
    <Facts
      label={t('findings.facts')}
      facts={[
        { label: t('facts.version'), value: active.version, number: true },
        { label: t('facts.approvedBy'), value: active.reviewed_by ?? '—' },
        { label: t('facts.approvedOn'), value: active.reviewed_at ? formatDate(lang, active.reviewed_at) : '—' },
        { label: t('facts.categories'), value: document.categories.length, number: true },
        { label: t('facts.types'), value: document.types.length, number: true },
        {
          label: t('facts.fingerprint'),
          value: summary ? (
            <code title={`SHA-256 ${summary.document_sha256}`}>{shortFingerprint(summary.document_sha256)}</code>
          ) : (
            '…'
          ),
        },
      ]}
    />
  );
}
