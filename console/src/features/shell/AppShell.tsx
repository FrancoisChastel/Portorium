import { useEffect, useRef } from 'react';
import { Link, NavLink, Outlet, useLocation } from 'react-router';
import { useCan, useSession, useSignedIn } from '../../auth/SessionProvider';
import { Icon } from '../../components/ui/Icon';
import { LanguageSwitch } from '../../components/ui/LanguageSwitch';
import { requestPageFocus, takePageFocusRequest } from '../../components/ui/pageFocus';
import { useT } from '../../i18n/I18nProvider';
import { initialsOf, ROLE_LABELS } from '../roles';
import { isApple, SearchProvider, useOpenSearch } from '../search/SearchProvider';
import './shell.css';

/** After a navigation, the new page's heading takes the focus (see pageFocus). */
function useFocusOnNavigation() {
  const { pathname } = useLocation();
  const previous = useRef(pathname);
  useEffect(() => {
    if (previous.current === pathname) {
      return undefined;
    }
    previous.current = pathname;
    requestPageFocus();
    // A page whose heading is already there has mounted before this effect: focus it now.
    const frame = window.requestAnimationFrame(() => {
      const heading = document.querySelector<HTMLElement>('[data-page-heading]');
      if (heading && takePageFocusRequest()) {
        heading.focus();
      }
    });
    return () => window.cancelAnimationFrame(frame);
  }, [pathname]);
}

/** Opens the search for declarations; ⌘K or Ctrl+K does the same from anywhere in the shell. */
function SearchTrigger() {
  const t = useT();
  const openSearch = useOpenSearch();
  if (!openSearch) {
    return null;
  }
  const apple = isApple();
  return (
    <button
      type="button"
      className="search-trigger"
      onClick={() => openSearch()}
      aria-keyshortcuts={apple ? 'Meta+K' : 'Control+K'}
    >
      <Icon name="search" />
      <span className="search-trigger__text">{t('search.trigger')}</span>
      <kbd aria-hidden="true">{apple ? '⌘K' : 'Ctrl K'}</kbd>
    </button>
  );
}

export function AppShell() {
  return (
    <SearchProvider>
      <Shell />
    </SearchProvider>
  );
}

function Shell() {
  const t = useT();
  const person = useSignedIn();
  const { signOut } = useSession();
  const canRead = useCan('outcomes:read');
  const isOfficer = useCan('outcomes:record');
  useFocusOnNavigation();
  const role = person.roles[0];

  return (
    <div className="app">
      <a className="skip-link" href="#main">
        {t('shell.skip')}
      </a>
      <header className="app-bar">
        <Link to="/" className="brand">
          <span className="brand__mark" aria-hidden="true" />
          Portorium
        </Link>
        <nav className="app-nav" aria-label={t('shell.nav')}>
          {isOfficer ? (
            <NavLink to="/" end>
              {t('nav.home')}
            </NavLink>
          ) : null}
          {canRead ? <NavLink to="/findings">{t('nav.findings')}</NavLink> : null}
          {canRead ? <NavLink to="/versions">{t('nav.versions')}</NavLink> : null}
        </nav>
        <div className="app-bar__end">
          <SearchTrigger />
          <LanguageSwitch />
          <div className="me">
            <span className="avatar" aria-hidden="true">
              {initialsOf(person.name)}
            </span>
            <span className="me__text">
              <span className="me__name">{person.name}</span>
              <span className="me__role">{role ? t(ROLE_LABELS[role]) : person.subject}</span>
            </span>
          </div>
          <button
            type="button"
            className="button button--ghost app-bar__sign-out"
            onClick={() => {
              signOut('signed-out');
            }}
          >
            <Icon name="signOut" />
            <span className="app-bar__sign-out-text">{t('shell.signOut')}</span>
          </button>
        </div>
      </header>
      <main className="app-main" id="main" tabIndex={-1}>
        <Outlet />
      </main>
    </div>
  );
}
