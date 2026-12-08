import { useEffect, useMemo, useState } from 'react';
import { Link, useLocation, useNavigate, useParams } from 'react-router';
import { ApiProblem } from '../../api/problems';
import { Facts } from '../../components/ui/Facts';
import { PageHeading } from '../../components/ui/PageHeading';
import { Loading, ProblemView } from '../../components/ui/StateViews';
import { useI18n } from '../../i18n/I18nProvider';
import { changeMarks, diffTaxonomies } from '../../lib/diff';
import { documentOf, shortFingerprint, statusOf, type TaxonomyVersion } from '../../lib/taxonomy';
import { StatusPill } from '../findings/badges';
import { TaxonomyBrowser } from '../findings/TaxonomyBrowser';
import { NotFoundPage } from '../shell/NotFoundPage';
import { useActiveTaxonomy, useTaxonomyList, useTaxonomyVersion } from '../taxonomy/queries';
import { ChangesPanel } from './ChangesPanel';
import { ReviewPanel } from './ReviewPanel';
import './versions.css';

/** One version: its review, what it changes, and its content. */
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
  return <VersionView version={query.data} />;
}

function VersionView({ version }: { version: TaxonomyVersion }) {
  const { t, tp } = useI18n();
  const location = useLocation();
  const navigate = useNavigate();
  const active = useActiveTaxonomy();
  const list = useTaxonomyList();
  const document = documentOf(version);
  const status = statusOf(version.status);
  const summary = list.data?.find((item) => item.version === version.version);
  const inForce = active.data ?? null;
  const compared = status === 'draft' || status === 'rejected' ? inForce : null;
  const diff = useMemo(
    () => (compared && compared.version !== version.version ? diffTaxonomies(documentOf(compared), document) : null),
    [compared, version.version, document],
  );
  // Shown once: the history entry forgets it, so a reload or a return does not repeat it.
  const [justCreated] = useState(
    () => typeof location.state === 'object' && location.state !== null && 'created' in location.state,
  );
  useEffect(() => {
    if (justCreated) {
      void navigate({ search: location.search }, { replace: true, state: null });
    }
  }, []); // Once, on arrival.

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

      <ReviewPanel version={version} />

      {diff && compared ? <ChangesPanel diff={diff} before={documentOf(compared)} after={document} comparedWith={compared.version} /> : null}
      {(status === 'draft' || status === 'rejected') && !active.isPending && inForce === null ? (
        <p className="notice notice--info page-notice">{t('changes.firstVersion')}</p>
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
              value: summary ? (
                <code title={`SHA-256 ${summary.document_sha256}`}>{shortFingerprint(summary.document_sha256)}</code>
              ) : (
                '…'
              ),
            },
          ]}
        />
        <TaxonomyBrowser taxonomy={document} {...(diff ? { marks: changeMarks(diff) } : {})} />
      </section>
    </div>
  );
}
