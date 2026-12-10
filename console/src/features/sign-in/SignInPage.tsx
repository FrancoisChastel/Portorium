import { useMutation } from '@tanstack/react-query';
import { useState, type FormEvent } from 'react';
import { Navigate, useLocation, useNavigate } from 'react-router';
import { unwrap } from '../../api/problems';
import { useApi, useSession } from '../../auth/SessionProvider';
import { Icon } from '../../components/ui/Icon';
import { LanguageSwitch } from '../../components/ui/LanguageSwitch';
import { PageHeading } from '../../components/ui/PageHeading';
import { requestPageFocus } from '../../components/ui/pageFocus';
import { Loading, ProblemView } from '../../components/ui/StateViews';
import { useI18n } from '../../i18n/I18nProvider';
import { PEOPLE, type Person } from '../people';
import { initialsOf, ROLE_LABELS } from '../roles';
import { useConsoleConfig } from '../taxonomy/queries';
import './sign-in.css';

/** Each role's home: officers' own work, the findings list for the others (see HomePage). */
const HOME = '/';

/** A path within the console to return to after sign-in; anything else goes home. */
export function destination(state: unknown): string {
  if (typeof state !== 'object' || state === null || !('from' in state) || typeof state.from !== 'string') {
    return HOME;
  }
  const within = /^\/(?![/\\])/.test(state.from) && !state.from.includes('\\');
  return within && !state.from.startsWith('/sign-in') ? state.from : HOME;
}

/**
 * Sign-in. Development sign-in (a fictional person, no password) is offered only when the API
 * says so; otherwise the page says that sign-in with the identity provider is not available yet.
 */
export function SignInPage() {
  const { t } = useI18n();
  const { session, ended } = useSession();
  const config = useConsoleConfig();
  const location = useLocation();

  if (session !== null) {
    // Where signing in goes too, so that the two never send the person to different pages.
    return <Navigate to={destination(location.state)} replace />;
  }
  const offered = config.data?.dev_sign_in === true;

  return (
    <div className="sign-in">
      <title>{`${t('signIn.title')} · Portorium`}</title>
      {offered ? (
        <div className="dev-banner" role="note">
          <Icon name="alert" />
          <p>
            <strong>{t('signIn.banner.title')}</strong> <span>{t('signIn.banner.body')}</span>
          </p>
        </div>
      ) : null}
      <main className="sign-in__main" id="main">
        <div className="sign-in__intro">
          <p className="brand brand--large">
            <span className="brand__mark" aria-hidden="true" />
            Portorium
          </p>
          <PageHeading>{t('signIn.title')}</PageHeading>
          <p className="sign-in__lede">{t(offered ? 'signIn.lede' : 'signIn.lede.provider')}</p>
          {ended ? (
            <p className="notice notice--info" role="status">
              {t(ended === 'expired' ? 'signIn.ended.expired' : 'signIn.ended.signedOut')}
            </p>
          ) : null}
        </div>
        {config.isPending ? <Loading label={t('signIn.loading')} /> : null}
        {config.isError ? <ProblemView error={config.error} onRetry={() => void config.refetch()} /> : null}
        {config.isSuccess && offered ? <DevSignInForm /> : null}
        {config.isSuccess && !offered ? <ProviderUnavailable /> : null}
      </main>
    </div>
  );
}

function ProviderUnavailable() {
  const { t } = useI18n();
  return (
    <section className="sign-in__form card" aria-labelledby="provider-heading">
      <h2 className="section-title" id="provider-heading">
        {t('signIn.provider.title')}
      </h2>
      <p>{t('signIn.provider.body')}</p>
      <div className="sign-in__language">
        <span className="field__label">{t('language.label')}</span>
        <LanguageSwitch />
      </div>
    </section>
  );
}

function DevSignInForm() {
  const { t } = useI18n();
  const { signIn } = useSession();
  const api = useApi();
  const navigate = useNavigate();
  const location = useLocation();
  const [subject, setSubject] = useState(PEOPLE[0]?.subject ?? '');
  const person = PEOPLE.find((candidate) => candidate.subject === subject) ?? PEOPLE[0];

  const signingIn = useMutation({
    mutationFn: (chosen: Person) =>
      unwrap(api.POST('/v1/dev/sign-in', { body: { subject: chosen.subject, roles: [chosen.role] } })),
    onSuccess: (signedIn, chosen) => {
      signIn({
        token: signedIn.token,
        expiresAt: signedIn.expires_at,
        subject: chosen.subject,
        name: chosen.name,
        roles: [chosen.role],
      });
      requestPageFocus();
      void navigate(destination(location.state), { replace: true });
    },
  });

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (person) {
      signingIn.mutate(person);
    }
  };

  return (
    <form className="sign-in__form card" onSubmit={submit}>
      <fieldset className="people">
        <legend className="people__legend">{t('signIn.who')}</legend>
        {PEOPLE.map((candidate) => (
          <label key={candidate.subject} className="person">
            <input
              type="radio"
              name="person"
              value={candidate.subject}
              checked={candidate.subject === subject}
              onChange={() => setSubject(candidate.subject)}
            />
            <span className="avatar" aria-hidden="true">
              {initialsOf(candidate.name)}
            </span>
            <span className="person__text">
              <span className="person__name">{candidate.name}</span>
              <span className="person__role">{t(ROLE_LABELS[candidate.role])}</span>
              <span className="person__duty">{t(candidate.duty)}</span>
            </span>
            <code className="person__subject" title={t('signIn.subject')}>
              {candidate.subject}
            </code>
          </label>
        ))}
      </fieldset>

      <div className="sign-in__language">
        <span className="field__label">{t('language.label')}</span>
        <LanguageSwitch />
      </div>

      {signingIn.isError ? <ProblemView error={signingIn.error} /> : null}

      <button type="submit" className="button button--primary sign-in__submit" disabled={signingIn.isPending}>
        {signingIn.isPending ? t('signIn.submitting') : t('signIn.submit', { name: person?.name ?? '' })}
        <Icon name="chevron" />
      </button>
    </form>
  );
}
