import { test, type Page } from '@playwright/test';
import { ensureDraft, INVALID_TAXONOMY, LANGS, signIn, WIDTHS, type Lang } from './support';

/**
 * Each screen at 320, 768, 1024 and 1440 pixels wide, in English and French, under e2e/screenshots/
 * (ignored by git). They show the window as a person sees it, 900 pixels high; the review of a
 * draft is also captured whole.
 */
const DIRECTORY = 'e2e/screenshots';

async function shoot(page: Page, name: string, lang: Lang, width: number, fullPage = false) {
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({ path: `${DIRECTORY}/${name}-${lang}-${width}.png`, fullPage, animations: 'disabled' });
}

for (const lang of LANGS) {
  for (const width of WIDTHS) {
    test.describe(`${lang} at ${width}px`, () => {
      test.use({ viewport: { width, height: 900 } });

      test('sign-in, findings list and type detail', async ({ page }) => {
        await page.goto('sign-in');
        if (lang === 'fr') {
          await page.getByRole('button', { name: 'Français' }).click();
        }
        await shoot(page, '01-sign-in', lang, width);

        await signIn(page, 'M. Okafor', lang);
        await page.goto('findings?type=VAL.001');
        await page.getByRole('heading', { level: 2, name: /Under-valuation|Sous-évaluation/ }).waitFor();
        await shoot(page, '02-findings', lang, width);

        await page.goto(`findings?category=ORG&q=${lang === 'fr' ? 'origine' : 'origin'}&type=ORG.001`);
        await page.getByRole('heading', { level: 2 }).filter({ hasText: /origin|origine/ }).first().waitFor();
        await shoot(page, '03-findings-search', lang, width);
      });

      test("the officer's home, the declaration, the search and the auditor's view", async ({ page }) => {
        await signIn(page, 'M. Okafor', lang);
        await page.locator('.work-row').first().waitFor();
        await shoot(page, '08-home', lang, width);

        // A car amended to an established importer, held at the control its first version got.
        await page.goto('declarations/DEV-2026-000301');
        await page.locator('.point').first().waitFor();
        await shoot(page, '09-declaration', lang, width);
        if (width === 1440) {
          await shoot(page, '09-declaration-full', lang, width, true);
        }

        await page.locator('.instruction .button--primary').click();
        await page.getByRole('dialog').waitFor();
        await shoot(page, '10-declaration-reason', lang, width);
        await page.keyboard.press('Escape');

        await page.keyboard.press('ControlOrMeta+k');
        await page.keyboard.type('DEV-2026-00030');
        await page.locator('.found').first().waitFor();
        await page.keyboard.press('ArrowDown');
        await page.locator('.peek').filter({ hasText: 'DEV-2026-000302' }).locator('.peek__facts').waitFor();
        await shoot(page, '11-search-peek', lang, width);
        await page.keyboard.press('Escape');

        // The officer's own inspection in progress, and where continuing it lands for now.
        await page.goto('declarations/DEV-2026-000201');
        await page.locator('.instruction a.button--primary').waitFor();
        await shoot(page, '12-declaration-in-progress', lang, width);
        await page.locator('.instruction a.button--primary').click();
        await page.locator('.notice--info').waitFor();
        await shoot(page, '13-inspection-placeholder', lang, width);

        await page.getByRole('button', { name: /Sign out|Se déconnecter/ }).click();
        await signIn(page, 'E. Dubois', lang);
        await page.goto('declarations/DEV-2026-000301');
        await page.locator('.details__facts').first().waitFor();
        await shoot(page, '14-declaration-auditor', lang, width);
        if (width === 1440) {
          await shoot(page, '14-declaration-auditor-full', lang, width, true);
        }
      });

      test('versions, review and upload', async ({ page, request }) => {
        const draft = await ensureDraft(request);
        await signIn(page, 'B. Silva', lang);

        await page.goto('versions');
        await page.getByRole('table').waitFor();
        await shoot(page, '04-versions', lang, width);

        await page.goto(`versions/${draft}?type=VAL.001`);
        await page.getByRole('region', { name: /What changed|Modifications/ }).waitFor();
        await shoot(page, '05-version-review', lang, width);
        if (width === 1440) {
          await shoot(page, '05-version-review-full', lang, width, true);
        }

        await page.getByRole('button', { name: /Sign out|Se déconnecter/ }).click();
        await signIn(page, 'A. Novak', lang);
        await page.goto(`versions/${draft}`);
        await page.getByText(/You wrote this version|Vous avez rédigé cette version/).waitFor();
        await shoot(page, '06-version-author', lang, width);

        await page.goto('versions');
        await page.getByRole('button', { name: /New version|Nouvelle version/ }).click();
        await page.getByLabel(/JSON file|Fichier JSON/).setInputFiles({
          name: 'findings.json',
          mimeType: 'application/json',
          buffer: Buffer.from(INVALID_TAXONOMY),
        });
        await page.getByRole('button', { name: /Create the draft|Créer le projet/ }).click();
        await page.getByRole('alert').waitFor();
        await shoot(page, '07-upload-problems', lang, width);
      });
    });
  }
}
