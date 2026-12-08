import { Link } from 'react-router';
import { useCan, useSignedIn } from '../../auth/SessionProvider';
import { Facts } from '../../components/ui/Facts';
import { PageHeading } from '../../components/ui/PageHeading';
import { EmptyState, Loading, ProblemView } from '../../components/ui/StateViews';
import { formatDate } from '../../i18n/catalogue';
import { useI18n, useT } from '../../i18n/I18nProvider';
import { documentOf, shortFingerprint, type TaxonomyDocument, type TaxonomySummary, type TaxonomyVersion } from '../../lib/taxonomy';
import { personLabel } from '../people';
import { PersonName } from '../PersonName';
import { useActiveTaxonomy, useTaxonomyList } from '../taxonomy/queries';
import { TaxonomyBrowser } from './TaxonomyBrowser';

/** The findings list in force: what an inspection can record. */
export function FindingsPage() {
  const t = useT();
  const canRead = useCan('outcomes:read');
  return (
    <div className="page">
      <title>{`${t('findings.title')} · Portorium`}</title>
      {canRead ? (
        <ActiveFindings />
      ) : (
        <>
          <PageHeading>{t('findings.title')}</PageHeading>
          <p className="page-sub">{t('problem.forbidden')}</p>
        </>
      )}
    </div>
  );
}

function ActiveFindings() {
  const t = useT();
  const active = useActiveTaxonomy();
  const canWrite = useCan('taxonomy:write');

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
          action={canWrite ? <Link to="/versions">{t('findings.none.action')}</Link> : undefined}
        >
          <p>{t('findings.none.body')}</p>
        </EmptyState>
      </>
    );
  }
  const inForce = active.data;
  const document = documentOf(inForce);
  return (
    <>
      <header className="page-header">
        <div>
          <PageHeading>{t('findings.title')}</PageHeading>
          <p className="page-sub">{t('findings.lede', { version: inForce.version })}</p>
        </div>
      </header>
      <AwaitingReview />
      {document ? (
        <>
          <VersionFacts inForce={inForce} document={document} />
          <TaxonomyBrowser taxonomy={document} />
        </>
      ) : (
        <ProblemView error={null} title={t('problem.document.title')} message={t('problem.document')} />
      )}
    </>
  );
}

/** Points a second administrator to a draft that waits for them. */
function AwaitingReview() {
  const t = useT();
  const person = useSignedIn();
  const canApprove = useCan('taxonomy:approve');
  const list = useTaxonomyList();
  const draft = (list.data ?? []).find(
    (item: TaxonomySummary) => item.status === 'draft' && item.created_by !== person.subject,
  );
  if (!canApprove || !draft) {
    return null;
  }
  return (
    <p className="notice notice--todo page-notice">
      <span>{t('findings.awaiting', { version: draft.version, author: personLabel(draft.created_by) })}</span>
      <Link to={`/versions/${draft.version}`}>{t('findings.awaiting.action', { version: draft.version })}</Link>
    </p>
  );
}

function VersionFacts({ inForce, document }: { inForce: TaxonomyVersion; document: TaxonomyDocument }) {
  const { t, lang } = useI18n();
  return (
    <Facts
      label={t('findings.facts')}
      facts={[
        { label: t('facts.version'), value: inForce.version, number: true },
        { label: t('facts.approvedBy'), value: inForce.reviewed_by ? <PersonName subject={inForce.reviewed_by} /> : '—' },
        { label: t('facts.approvedOn'), value: inForce.reviewed_at ? formatDate(lang, inForce.reviewed_at) : '—' },
        { label: t('facts.categories'), value: document.categories.length, number: true },
        { label: t('facts.types'), value: document.types.length, number: true },
        {
          label: t('facts.fingerprint'),
          value: <code title={`SHA-256 ${inForce.document_sha256}`}>{shortFingerprint(inForce.document_sha256)}</code>,
        },
      ]}
    />
  );
}
