import { defineConfig, devices } from '@playwright/test';

/**
 * End-to-end tests run against `make dev` (from the repository root), which serves the console
 * on 127.0.0.1:5174 and the API on 127.0.0.1:18080 with a seeded findings list.
 */
export default defineConfig({
  testDir: './e2e',
  timeout: 30_000,
  expect: { timeout: 10_000 },
  // The journeys share one development database, so they run one after the other.
  workers: 1,
  fullyParallel: false,
  reporter: [['list']],
  outputDir: 'test-results',
  use: {
    baseURL: process.env.CONSOLE_URL ?? 'http://127.0.0.1:5174/console/',
    trace: 'retain-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
});
