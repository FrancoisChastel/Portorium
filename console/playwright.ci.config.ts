import { defineConfig } from '@playwright/test';
import base from './playwright.config';

/**
 * The journeys, the accessibility checks and the CSP check against the build that the API
 * serves, as in production. Playwright starts the API itself (scripts/e2e-server.sh) on a
 * throwaway database. Run `npm run build` first; CI does.
 */
const API = 'http://127.0.0.1:18080';

export default defineConfig({
  ...base,
  testMatch: ['review.spec.ts', 'a11y.spec.ts', 'csp.spec.ts'],
  use: { ...base.use, baseURL: `${API}/console/` },
  webServer: {
    command: 'bash ../scripts/e2e-server.sh',
    url: `${API}/health`,
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
    stdout: 'ignore',
    stderr: 'pipe',
  },
});
