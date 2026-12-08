import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useLocation, useNavigate, useParams } from 'react-router';
import { ApiProblem } from '../../api/problems';
import { useCan, useSignedIn } from '../../auth/SessionProvider';
import { Facts } from '../../components/ui/Facts';
import { PageHeading } from '../../components/ui/PageHeading';
import { Loading, ProblemView } from '../../components/ui/StateViews';
import { useI18n } from '../../i18n/I18nProvider';
import { changeMarks, diffTaxonomies, type TaxonomyDiff } from '../../lib/diff';
import {
  documentOf,
  shortFingerprint,
  statusOf,
  type TaxonomyDocument,
  type TaxonomyVersion,
} from '../../lib/taxonomy';
import { StatusPill } from '../findings/badges';
import { TaxonomyBrowser } from '../findings/TaxonomyBrowser';
import { NotFoundPage } from '../shell/NotFoundPage';
import { useActiveTaxonomy, useReviewTaxonomy, useTaxonomyVersion } from '../taxonomy/queries';
import { ChangesPanel } from './ChangesPanel';
import { DecisionPanel, type Readiness } from './DecisionPanel';
import { ReviewSummary } from './ReviewSummary';
import './versions.css';

/** One version: where it stands, what it changes, the decision on it, and its content. */
export function VersionPage() {
  const { version: param } = useParams();
  const number = Number(param);
  if (!Number.isInteger(number) || number < 1) {
    return <NotFoundPage />;
  }
  return <Version number={number} />;
}

function Version({ number }: { number: number }) {
  const { t } = useI18n();
  const query = useTaxonomyVersion(number);

  if (query.isPending) {
    return <Loading label={t('version.loading')} />;
  }
  if (query.isError) {
    if (query.error instanceof ApiProblem && query.error.status === 404) {
      return <NotFoundPage />;
    }
    return <ProblemView error={query.error} onRetry={() => void query.refetch()} />;
  }
  const document = documentOf(query.data);
  if (document === null) {
    return <ProblemView error={null} title={t('problem.document.title')} message={t('problem.document')} />;
  }
  return <VersionView version={query.data} document={document} />;
}

/** The comparison with the version in force, as the reviewer needs it before deciding. */
type Comparison =
  | { readonly state: 'loading' }
  | { readonly state: 'failed'; readonly error: unknown; readonly retry: () => void }
  | { readonly state: 'first' }
  | { readonly state: 'none' }
  | { readonly state: 'ready'; readonly diff: TaxonomyDiff; readonly with: TaxonomyVersion; readonly before: TaxonomyDocument };

function useComparison(version: TaxonomyVersion, document: TaxonomyDocument): Comparison {
  const active = useActiveTaxonomy();
  const status = statusOf(version.status);
  const wanted = status === 'draft' || status === 'rejected';
  return useMemo((): Comparison => {
    if (!wanted) {
      return { state: 'none' };
    }
    if (active.isPending) {
      return { state: 'loading' };
    }
    if (active.isError) {
      return { state: 'failed', error: active.error, retry: () => void active.refetch() };
    }
    if (active.data === null) {
      return { state: 'first' };
    }
    const before = documentOf(active.data);
    if (before === null) {
      return { state: 'failed', error: null, retry: () => void active.refetch() };
    }
    return { state: 'ready', diff: diffTaxonomies(before, document), with: active.data, before };
  }, [wanted, active, document]);
}

function readinessOf(comparison: Comparison): Readiness {
  if (comparison.state === 'loading') {
    return 'loading';
  }
  return comparison.state === 'failed' ? 'failed' : 'ready';
}

function VersionView({ version, document }: { version: TaxonomyVersion; document: TaxonomyDocument }) {
  const { t, tp } = useI18n();
  const location = useLocation();
  const navigate = useNavigate();
  const person = useSignedIn();
  const canApprove = useCan('taxonomy:approve');
  const review = useReviewTaxonomy(version.version);
  const comparison = useComparison(version, document);
  const status = statusOf(version.status);
  const isAuthor = version.created_by === person.subject;
  const outcome = review.isSuccess ? review.variables.decision : null;

  // Shown once: the history entry forgets it, so a reload or a return does not repeat it.
  const [justCreated] = useState(
    () => typeof location.state === 'object' && location.state !== null && 'created' in location.state,
  );
  const cleared = useRef(false);
  useEffect(() => {
    if (justCreated && !cleared.current) {
      cleared.current = true;
      void navigate({ search: location.search }, { replace: true, state: null });
    }
  }, [justCreated, navigate, location.search]);

  const decision = status === 'draft' && (isAuthor || canApprove);
  const diff = comparison.state === 'ready' ? comparison.diff : null;

  return (
    <div className="page">
      <title>{`${t('versions.name', { version: version.version })} · Portorium`}</title>
      <nav className="crumbs" aria-label={t('crumbs.label')}>
        <ol>
          <li>
            <Link to="/versions">{t('nav.versions')}</Link>
          </li>
          <li aria-current="page">{t('versions.name', { version: version.version })}</li>
        </ol>
      </nav>
      <header className="page-header">
        <PageHeading>
          <span className="version-title">
            {t('versions.name', { version: version.version })}
            <StatusPill status={version.status} />
          </span>
        </PageHeading>
      </header>
      {justCreated ? (
        <p className="notice notice--ok page-notice" role="status">
          {t('version.created', { version: version.version })}
        </p>
      ) : null}

      <ReviewSummary version={version} outcome={outcome} />
      <ComparisonView comparison={comparison} after={document} />
      {decision ? (
        <DecisionPanel
          version={version.version}
          review={review}
          mode={isAuthor ? 'withdraw' : 'review'}
          readiness={readinessOf(comparison)}
        />
      ) : null}

      <section className="version-content" aria-labelledby="content-heading">
        <h2 className="section-title" id="content-heading">
          {t('version.content', { version: version.version })}
        </h2>
        <Facts
          label={t('version.facts')}
          facts={[
            { label: t('facts.languages'), value: document.languages.join(', ') },
            { label: t('facts.categories'), value: document.categories.length, number: true },
            { label: t('facts.types'), value: document.types.length, number: true },
            {
              label: t('facts.changedTypes'),
              value: diff ? tp('changes.count', diff.typesChanged.length + diff.typesAdded.length) : '—',
            },
            {
              label: t('facts.fingerprint'),
              value: <code title={`SHA-256 ${version.document_sha256}`}>{shortFingerprint(version.document_sha256)}</code>,
            },
          ]}
        />
        <TaxonomyBrowser taxonomy={document} {...(diff ? { marks: changeMarks(diff) } : {})} />
      </section>
    </div>
  );
}

function ComparisonView({ comparison, after }: { comparison: Comparison; after: TaxonomyDocument }) {
  const { t } = useI18n();
  switch (comparison.state) {
    case 'none':
      return null;
    case 'loading':
      return <Loading label={t('changes.loading')} />;
    case 'failed':
      return (
        <ProblemView
          error={comparison.error}
          title={t('changes.failed')}
          onRetry={comparison.retry}
          {...(comparison.error === null ? { message: t('problem.document') } : {})}
        />
      );
    case 'first':
      return <p className="notice notice--info page-notice">{t('changes.firstVersion')}</p>;
    case 'ready':
      return (
        <ChangesPanel diff={comparison.diff} before={comparison.before} after={after} comparedWith={comparison.with.version} />
      );
  }
}
