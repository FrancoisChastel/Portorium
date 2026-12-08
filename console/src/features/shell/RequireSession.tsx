import { Navigate, useLocation } from 'react-router';
import { useSession } from '../../auth/SessionProvider';
import { AppShell } from './AppShell';

/** Screens behind sign-in. Without a session, the person is sent to sign in and back. */
export function RequireSession() {
  const { session } = useSession();
  const location = useLocation();
  if (session === null) {
    return <Navigate to="/sign-in" replace state={{ from: `${location.pathname}${location.search}` }} />;
  }
  return <AppShell />;
}
