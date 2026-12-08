import { Navigate, type RouteObject } from 'react-router';
import { FindingsPage } from './features/findings/FindingsPage';
import { NotFoundPage } from './features/shell/NotFoundPage';
import { RequireSession } from './features/shell/RequireSession';
import { RouteError } from './features/shell/RouteError';
import { SignInPage } from './features/sign-in/SignInPage';
import { VersionPage } from './features/versions/VersionPage';
import { VersionsPage } from './features/versions/VersionsPage';

/** The API serves the console under this path (ADR 0010). */
export const BASENAME = '/console';

/**
 * Only screens that exist are routed; the shell links to them by role. A page that fails while
 * rendering shows RouteError inside the shell, so navigation stays available.
 */
export const routes: RouteObject[] = [
  { path: '/sign-in', element: <SignInPage />, errorElement: <RouteError /> },
  {
    element: <RequireSession />,
    errorElement: <RouteError />,
    children: [
      {
        errorElement: <RouteError />,
        children: [
          { index: true, element: <Navigate to="/findings" replace /> },
          { path: 'findings', element: <FindingsPage /> },
          { path: 'versions', element: <VersionsPage /> },
          { path: 'versions/:version', element: <VersionPage /> },
          { path: '*', element: <NotFoundPage /> },
        ],
      },
    ],
  },
];
