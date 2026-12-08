import { Link } from 'react-router';
import { PageHeading } from '../../components/ui/PageHeading';
import { useT } from '../../i18n/I18nProvider';

export function NotFoundPage() {
  const t = useT();
  return (
    <div className="page page--narrow">
      <title>{`${t('notFound.title')} · Portorium`}</title>
      <PageHeading>{t('notFound.title')}</PageHeading>
      <p className="page-sub">{t('notFound.body')}</p>
      <p>
        <Link to="/findings">{t('notFound.home')}</Link>
      </p>
    </div>
  );
}
