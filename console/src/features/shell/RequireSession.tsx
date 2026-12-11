import { Navigate, useLocation } from 'react-router';
import { useSession } from '../../auth/SessionProvider';
import { AppShell } from './AppShell';

/**
 * Screens behind sign-in. Without a session, the person is sent to sign in, and back to the page
 * when their session expired. After signing out they are not: on a shared computer, the next
 * person starts at their own home, not where the last one was.
 */
export function RequireSession() {
  const { session, ended } = useSession();
  const location = useLocation();
  if (session === null) {
    const back = ended === 'signed-out' ? undefined : { from: `${location.pathname}${location.search}` };
    return <Navigate to="/sign-in" replace state={back} />;
  }
  return <AppShell />;
}
