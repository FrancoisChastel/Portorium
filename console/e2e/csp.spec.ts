import { expect, test } from '@playwright/test';
import { API } from './support';

/**
 * The built console, served by the API under its content security policy (ADR 0010).
 * `make dev` serves it when console/dist exists; run `npm run build` first.
 */
test('the built console works under the content security policy', async ({ page, request }) => {
  const served = await request.get(`${API}/console/`);
  // Locally, `make dev` may run without a build; in CI the build must be there.
  test.skip(!process.env.CI && served.status() !== 200, 'No build is served: run `npm run build`, then `make dev`.');
  expect(served.status(), 'the API must serve the built console').toBe(200);
  expect(served.headers()['content-security-policy']).toContain("script-src 'self'");

  const refused: string[] = [];
  page.on('console', (message) => {
    if (/Content Security Policy|Refused to/i.test(message.text())) {
      refused.push(message.text());
    }
  });
  page.on('pageerror', (error) => refused.push(error.message));

  await page.goto(`${API}/console/sign-in`);
  await page.getByRole('radio', { name: /M\. Okafor/ }).check();
  await page.getByRole('button', { name: /Sign in as M\. Okafor/ }).click();
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Findings list');
  await page.goto(`${API}/console/findings?type=VAL.001`);
  await expect(page.getByRole('heading', { level: 2, name: /Under-valuation/ })).toBeVisible();

  const fontsLoaded = await page.evaluate(async () => {
    await document.fonts.ready;
    return document.fonts.check('16px "IBM Plex Sans"') && document.fonts.check('16px "IBM Plex Mono"');
  });
  expect(fontsLoaded).toBe(true);
  expect(refused).toEqual([]);
});
