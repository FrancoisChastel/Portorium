import { expect, test, type Page } from '@playwright/test';
import { decideWaiting, LANGS, signIn } from './support';

/**
 * WCAG 1.4.10: at 320 CSS pixels, no screen scrolls sideways, nor any dialog. A data table may
 * scroll inside its own frame, which the criterion allows; the page around it does not.
 */
async function expectNoSideways(page: Page, what: string) {
  await page.evaluate(() => document.fonts.ready);
  const overflow = await page.evaluate(() => {
    const root = document.documentElement;
    const dialogs = Array.from(
      document.querySelectorAll<HTMLDialogElement>('dialog[open]'),
      (dialog) => dialog.scrollWidth - dialog.clientWidth,
    );
    return Math.max(root.scrollWidth - root.clientWidth, ...dialogs, 0);
  });
  expect(overflow, what).toBe(0);
}

test.use({ viewport: { width: 320, height: 900 } });

for (const lang of LANGS) {
  test(`no screen scrolls sideways at 320 pixels (${lang})`, async ({ page, request }) => {
    const waiting = await decideWaiting(request);
    const fr = lang === 'fr';

    await page.goto('sign-in');
    if (fr) {
      await page.getByRole('button', { name: 'Français' }).click();
    }
    await expectNoSideways(page, 'sign-in');
    await signIn(page, 'M. Okafor', lang);
    await page.locator('.work-row').first().waitFor();
    await expectNoSideways(page, "officer's home");

    await page.goto(`declarations/${waiting}`);
    await page.locator('.point').first().waitFor();
    await expectNoSideways(page, 'declaration');

    await page.locator('.instruction .button').first().click();
    await page.getByRole('dialog').waitFor();
    await page.getByRole('button', { name: fr ? /Commencer le contrôle/ : /Start the inspection/ }).click();
    await expectNoSideways(page, 'opening with a reason');
    await page.keyboard.press('Escape');

    await page.keyboard.press('ControlOrMeta+k');
    await page.keyboard.type('DEV-2026-00030');
    await page.locator('.found').first().waitFor();
    await page.locator('.peek__facts').waitFor();
    await expectNoSideways(page, 'search and quick look');
    await page.keyboard.press('Escape');

    await page.goto('findings?type=VAL.001');
    await page.getByRole('heading', { level: 2, name: /Under-valuation|Sous-évaluation/ }).waitFor();
    await expectNoSideways(page, 'findings list');

    await page.goto('versions');
    await page.getByRole('table').waitFor();
    await expectNoSideways(page, 'versions');

    await page.goto('');
    await page.getByRole('button', { name: fr ? 'Se déconnecter' : 'Sign out' }).click();
    await signIn(page, 'E. Dubois', lang);
    await page.goto('declarations/DEV-2026-000301');
    await page.locator('.details__facts').first().waitFor();
    await expectNoSideways(page, 'declaration, auditor');
  });
}
