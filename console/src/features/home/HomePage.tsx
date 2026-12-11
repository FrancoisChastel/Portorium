import { Navigate } from 'react-router';
import { useCan } from '../../auth/SessionProvider';
import { OfficerHome } from './OfficerHome';

/** Home is each role's own work. Officers have theirs; the others start at the findings list. */
export function HomePage() {
  const isOfficer = useCan('outcomes:record');
  return isOfficer ? <OfficerHome /> : <Navigate to="/findings" replace />;
}
