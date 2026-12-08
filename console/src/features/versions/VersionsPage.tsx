import { useState } from 'react';
import { Link, useNavigate } from 'react-router';
import { useCan } from '../../auth/SessionProvider';
import { Icon } from '../../components/ui/Icon';
import { PageHeading } from '../../components/ui/PageHeading';
import { EmptyState, Loading, ProblemView } from '../../components/ui/StateViews';
import { formatDate } from '../../i18n/catalogue';
import { useI18n } from '../../i18n/I18nProvider';
import { shortFingerprint, type TaxonomySummary } from '../../lib/taxonomy';
import { StatusPill } from '../findings/badges';
import { PersonName } from '../PersonName';
import { useTaxonomyList } from '../taxonomy/queries';
import { NewVersionPanel } from './NewVersionPanel';
import './versions.css';

/** Every version of the findings list, with who wrote and who reviewed it. */
export function VersionsPage() {
  const { t } = useI18n();
  const canRead = useCan('outcomes:read');
  const canWrite = useCan('taxonomy:write');
  const [creating, setCreating] = useState(false);
  const navigate = useNavigate();

  if (!canRead) {
    return (
      <div className="page page--narrow">
        <title>{`${t('versions.title')} · Portorium`}</title>
        <PageHeading>{t('versions.title')}</PageHeading>
        <p className="page-sub">{t('problem.forbidden')}</p>
      </div>
    );
  }

  return (
    <div className="page">
      <title>{`${t('versions.title')} · Portorium`}</title>
      <header className="page-header">
        <div>
          <PageHeading>{t('versions.title')}</PageHeading>
          <p className="page-sub">{t('versions.lede')}</p>
        </div>
        {canWrite && !creating ? (
          <button
            type="button"
            className="button button--primary"
            aria-expanded={creating}
            aria-controls="new-version"
            onClick={() => {
              setCreating(true);
            }}
          >
            <Icon name="plus" />
            {t('versions.new')}
          </button>
        ) : null}
      </header>
      {creating ? (
        <NewVersionPanel
          id="new-version"
          onCancel={() => {
            setCreating(false);
          }}
          onCreated={(version) => {
            void navigate(`/versions/${version}`, { state: { created: true } });
          }}
        />
      ) : null}
      <VersionList />
    </div>
  );
}

function VersionList() {
  const { t } = useI18n();
  const list = useTaxonomyList();
  if (list.isPending) {
    return <Loading label={t('versions.loading')} />;
  }
  if (list.isError) {
    return <ProblemView error={list.error} onRetry={() => void list.refetch()} />;
  }
  if (list.data.length === 0) {
    return (
      <EmptyState title={t('versions.empty.title')}>
        <p>{t('versions.empty.body')}</p>
      </EmptyState>
    );
  }
  return (
    <div className="table-wrap">
      <table className="table">
        <caption className="visually-hidden">{t('versions.caption')}</caption>
        <thead>
          <tr>
            <th scope="col">{t('versions.column.version')}</th>
            <th scope="col">{t('versions.column.status')}</th>
            <th scope="col">{t('versions.column.written')}</th>
            <th scope="col">{t('versions.column.review')}</th>
            <th scope="col">{t('versions.column.content')}</th>
            <th scope="col">{t('versions.column.fingerprint')}</th>
          </tr>
        </thead>
        <tbody>
          {list.data.map((summary) => (
            <VersionRow key={summary.version} summary={summary} />
          ))}
        </tbody>
      </table>
    </div>
  );
}

function VersionRow({ summary }: { summary: TaxonomySummary }) {
  const { t, tp, lang } = useI18n();
  return (
    <tr>
      <th scope="row">
        <Link to={`/versions/${summary.version}`} className="table__primary">
          {t('versions.name', { version: summary.version })}
        </Link>
      </th>
      <td>
        <StatusPill status={summary.status} />
      </td>
      <td>
        <span className="table__who">
          <PersonName subject={summary.created_by} />
        </span>
        <span className="table__when">{formatDate(lang, summary.created_at)}</span>
      </td>
      <td>
        {summary.reviewed_by && summary.reviewed_at ? (
          <>
            <span className="table__who">
              <PersonName subject={summary.reviewed_by} />
            </span>
            <span className="table__when">{formatDate(lang, summary.reviewed_at)}</span>
          </>
        ) : (
          <span className="muted">{t('versions.notReviewed')}</span>
        )}
      </td>
      <td>
        {tp('versions.categories', summary.category_count)} · {tp('versions.types', summary.type_count)}
      </td>
      <td>
        <code className="table__fingerprint" title={`SHA-256 ${summary.document_sha256}`}>
          {shortFingerprint(summary.document_sha256)}
        </code>
      </td>
    </tr>
  );
}
