import { useMutation } from '@tanstack/react-query';
import { useState, type FormEvent } from 'react';
import { Navigate, useLocation, useNavigate } from 'react-router';
import { ApiProblem, unwrap } from '../../api/problems';
import { useApi, useSession } from '../../auth/SessionProvider';
import { Icon } from '../../components/ui/Icon';
import { LanguageSwitch } from '../../components/ui/LanguageSwitch';
import { PageHeading } from '../../components/ui/PageHeading';
import { requestPageFocus } from '../../components/ui/pageFocus';
import { ProblemView } from '../../components/ui/StateViews';
import { useI18n } from '../../i18n/I18nProvider';
import { initialsOf, ROLE_LABELS } from '../roles';
import { PEOPLE, type Person } from './people';
import './sign-in.css';

const HOME = '/findings';

/** A path within the console to return to after sign-in; anything else goes home. */
export function destination(state: unknown): string {
  if (typeof state !== 'object' || state === null || !('from' in state) || typeof state.from !== 'string') {
    return HOME;
  }
  const within = /^\/(?![/\\])/.test(state.from) && !state.from.includes('\\');
  return within && !state.from.startsWith('/sign-in') ? state.from : HOME;
}

/** Development sign-in: pick a fictional person and a language. Never offered in production. */
export function SignInPage() {
  const { t } = useI18n();
  const { session, ended, signIn } = useSession();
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
      navigate(destination(location.state), { replace: true });
    },
  });

  if (session !== null) {
    return <Navigate to={HOME} replace />;
  }

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (person) {
      signingIn.mutate(person);
    }
  };
  const unavailable = signingIn.error instanceof ApiProblem && signingIn.error.status === 404;

  return (
    <div className="sign-in">
      <title>{`${t('signIn.title')} · Portorium`}</title>
      <div className="dev-banner" role="note">
        <Icon name="alert" />
        <p>
          <strong>{t('signIn.banner.title')}</strong> <span>{t('signIn.banner.body')}</span>
        </p>
      </div>
      <main className="sign-in__main" id="main">
        <div className="sign-in__intro">
          <p className="brand brand--large">
            <span className="brand__mark" aria-hidden="true" />
            Portorium
          </p>
          <PageHeading>{t('signIn.title')}</PageHeading>
          <p className="sign-in__lede">{t('signIn.lede')}</p>
          {ended === 'expired' ? (
            <p className="notice notice--info" role="status">
              {t('signIn.ended.expired')}
            </p>
          ) : null}
          {ended === 'signed-out' ? (
            <p className="notice notice--info" role="status">
              {t('signIn.ended.signedOut')}
            </p>
          ) : null}
        </div>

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
            <span className="field__label" id="sign-in-language">
              {t('language.label')}
            </span>
            <LanguageSwitch />
          </div>

          {signingIn.isError ? (
            unavailable ? (
              <p className="notice notice--bad" role="alert">
                {t('signIn.unavailable')}
              </p>
            ) : (
              <ProblemView error={signingIn.error} />
            )
          ) : null}

          <button type="submit" className="button button--primary sign-in__submit" disabled={signingIn.isPending}>
            {signingIn.isPending
              ? t('signIn.submitting')
              : t('signIn.submit', { name: person?.name ?? '' })}
            <Icon name="chevron" />
          </button>
        </form>
      </main>
    </div>
  );
}
