import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { decideWaiting, ensureDraft, signIn, type Lang } from './support';

const WCAG = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];

async function expectAccessible(page: Page, what: string) {
  const results = await new AxeBuilder({ page }).withTags(WCAG).analyze();
  const found = results.violations.map((violation) => ({
    rule: violation.id,
    impact: violation.impact,
    nodes: violation.nodes.map((node) => node.target.join(' ')).slice(0, 5),
  }));
  expect(found, what).toEqual([]);
}

for (const lang of ['en', 'fr'] as const satisfies readonly Lang[]) {
  test(`the main pages pass the automated accessibility check (${lang})`, async ({ page, request }) => {
    const draft = await ensureDraft(request);

    await page.goto('sign-in');
    if (lang === 'fr') {
      await page.getByRole('button', { name: 'Français' }).click();
    }
    await expectAccessible(page, 'sign-in');

    await signIn(page, 'B. Silva', lang);
    await expectAccessible(page, 'findings list');

    await page.goto('findings?type=VAL.001');
    await expect(page.getByRole('heading', { level: 2, name: /Under-valuation|Sous-évaluation/ })).toBeVisible();
    await expectAccessible(page, 'finding type detail');

    await page.goto('versions');
    await expect(page.getByRole('table')).toBeVisible();
    await expectAccessible(page, 'versions');

    await page.goto(`versions/${draft}`);
    await expect(page.getByRole('region', { name: /What changed|Modifications/ })).toBeVisible();
    await expectAccessible(page, 'version under review');
  });
}

for (const lang of ['en', 'fr'] as const satisfies readonly Lang[]) {
  test(`the declaration screens pass the automated accessibility check (${lang})`, async ({ page, request }) => {
    const waiting = await decideWaiting(request);
    const fr = lang === 'fr';

    await signIn(page, 'M. Okafor', lang);
    await expect(page.getByRole('list', { name: fr ? 'En attente de contrôle' : 'Waiting for an inspection' })).toBeVisible();
    await expectAccessible(page, "officer's home");

    await page.goto(`declarations/${waiting}`);
    await expect(page.getByRole('region', { name: fr ? 'Points à vérifier' : 'What to check' })).toBeVisible();
    await expectAccessible(page, 'declaration, officer');

    await page.getByRole('button', { name: fr ? 'Contrôler cette déclaration' : 'Inspect this declaration' }).click();
    await expect(page.getByRole('dialog')).toBeVisible();
    await page.getByRole('button', { name: fr ? /Commencer le contrôle/ : /Start the inspection/ }).click();
    await expect(page.getByRole('dialog').locator('.field__error')).toBeVisible();
    await expectAccessible(page, 'opening with a reason');
    await page.keyboard.press('Escape');

    await page.keyboard.press('ControlOrMeta+k');
    await page.keyboard.type('DEV-2026-00030');
    await expect(page.getByRole('option').first()).toBeVisible();
    await expect(page.getByRole('complementary').locator('.peek__facts')).toBeVisible();
    await expectAccessible(page, 'search and peek');
    await page.keyboard.press('Escape');

    await page.getByRole('button', { name: fr ? 'Se déconnecter' : 'Sign out' }).click();
    await signIn(page, 'E. Dubois', lang);
    await page.goto('declarations/DEV-2026-000301');
    await expect(page.getByRole('region', { name: fr ? 'Comment la décision a été prise' : 'How the decision was made' })).toBeVisible();
    await expectAccessible(page, 'declaration, auditor');
  });
}

test('after sign-in the page heading has the focus, and the keyboard reaches the content first', async ({ page }) => {
  // A rule author starts at the findings list, with no draft waiting for them to review.
  await signIn(page, 'C. Mensah');
  await expect(page.getByRole('heading', { level: 1, name: 'Findings list' })).toBeFocused();

  await page.reload();
  await page.getByRole('heading', { level: 1, name: 'Findings list' }).waitFor();
  await page.keyboard.press('Tab');
  await expect(page.getByRole('link', { name: 'Skip to content' })).toBeFocused();
  await page.keyboard.press('Enter');
  await page.keyboard.press('Tab');

  const focused = page.locator(':focus');
  await expect(focused).toHaveText(/All categories/);
  expect(await focused.evaluate((element) => getComputedStyle(element).outlineStyle)).not.toBe('none');
});
