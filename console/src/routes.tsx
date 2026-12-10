import { type RouteObject } from 'react-router';
import { NotFoundPage } from './features/shell/NotFoundPage';
import { RequireSession } from './features/shell/RequireSession';
import { RouteError } from './features/shell/RouteError';
import { SignInPage } from './features/sign-in/SignInPage';

/** The API serves the console under this path (ADR 0010). */
export const BASENAME = '/console';

/**
 * Only screens that exist are routed; the shell links to them by role. A page that fails while
 * rendering shows RouteError inside the shell, so navigation stays available. Each screen is its
 * own chunk, loaded when it is first visited, so a person downloads only the screens they use.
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
          {
            index: true,
            lazy: async () => ({ Component: (await import('./features/home/HomePage')).HomePage }),
          },
          // Declaration numbers may hold slashes: the page takes the rest of the path.
          {
            path: 'declarations/*',
            lazy: async () => ({ Component: (await import('./features/declarations/DeclarationPage')).DeclarationPage }),
          },
          // Recording an inspection is the next phase (C2); until then, a page that says so.
          {
            path: 'inspections/:inspectionId',
            lazy: async () => ({
              Component: (await import('./features/inspections/InspectionPlaceholder')).InspectionPlaceholder,
            }),
          },
          {
            path: 'findings',
            lazy: async () => ({ Component: (await import('./features/findings/FindingsPage')).FindingsPage }),
          },
          {
            path: 'versions',
            lazy: async () => ({ Component: (await import('./features/versions/VersionsPage')).VersionsPage }),
          },
          {
            path: 'versions/:version',
            lazy: async () => ({ Component: (await import('./features/versions/VersionPage')).VersionPage }),
          },
          { path: '*', element: <NotFoundPage /> },
        ],
      },
    ],
  },
];
