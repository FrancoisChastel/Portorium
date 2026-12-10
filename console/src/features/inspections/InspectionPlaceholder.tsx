import { Link, useParams } from 'react-router';
import { useQuery } from '@tanstack/react-query';
import { unwrap } from '../../api/problems';
import { useApi, useSignedIn } from '../../auth/SessionProvider';
import { Icon } from '../../components/ui/Icon';
import { InspectionStatus } from '../../components/ui/InspectionStatus';
import { PageHeading } from '../../components/ui/PageHeading';
import { Loading, ProblemView } from '../../components/ui/StateViews';
import { formatDateTime } from '../../i18n/catalogue';
import { useI18n } from '../../i18n/I18nProvider';
import { declarationPath } from '../../lib/identifiers';

/**
 * Where an inspection opens. Recording what it finds is the next phase of the console (C2), which
 * replaces this page; until then it says so, and that nothing is lost.
 */
export function InspectionPlaceholder() {
  const { t, lang } = useI18n();
  const api = useApi();
  const { subject } = useSignedIn();
  const id = useParams().inspectionId ?? '';
  const inspection = useQuery({
    queryKey: ['inspections', subject, 'one', id],
    queryFn: () => unwrap(api.GET('/v1/inspections/{inspection_id}', { params: { path: { inspection_id: id } } })),
  });

  return (
    <div className="page page--narrow">
      <title>{`${t('placeholder.title')} · Portorium`}</title>
      {inspection.isPending ? <Loading label={t('placeholder.loading')} /> : null}
      {inspection.isError ? (
        <>
          <PageHeading>{t('placeholder.title')}</PageHeading>
          <ProblemView error={inspection.error} onRetry={() => void inspection.refetch()} />
        </>
      ) : null}
      {inspection.isSuccess ? (
        <>
          <PageHeading>
            {t('placeholder.heading')} <span className="mono">{inspection.data.declaration_id}</span>
          </PageHeading>
          <p className="page-sub">
            {t('placeholder.opened', { when: formatDateTime(lang, inspection.data.opened_at) })}{' '}
            <InspectionStatus status={inspection.data.status} />
          </p>
          <p className="notice notice--info">
            <Icon name="info" />
            <span>{t('placeholder.body')}</span>
          </p>
          <div className="actions">
            <Link className="button button--secondary" to={declarationPath(inspection.data.declaration_id)}>
              <Icon name="back" />
              {t('placeholder.back')}
            </Link>
            <Link className="button button--ghost" to="/">
              {t('nav.home')}
            </Link>
          </div>
        </>
      ) : null}
    </div>
  );
}
