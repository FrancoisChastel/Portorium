import { Link, useRouteError } from 'react-router';
import { Icon } from '../../components/ui/Icon';
import { useT } from '../../i18n/I18nProvider';

/**
 * Shown instead of a page that failed while rendering, in the person's language. The error
 * itself is logged to the browser's console for whoever investigates, never shown on screen.
 */
export function RouteError() {
  const t = useT();
  const error = useRouteError();
  console.error(error);
  return (
    <div className="page page--narrow route-error" role="alert">
      <title>{`${t('routeError.title')} · Portorium`}</title>
      <h1 className="page-heading">
        <Icon name="alert" /> {t('routeError.title')}
      </h1>
      <p className="page-sub">{t('routeError.body')}</p>
      <div className="actions">
        <button type="button" className="button button--primary" onClick={() => window.location.reload()}>
          {t('routeError.reload')}
        </button>
        <Link className="button button--secondary" to="/findings">
          {t('notFound.home')}
        </Link>
      </div>
    </div>
  );
}
