import { expect, test } from '@playwright/test';
import { ensureDraft, signIn } from './support';

test.describe.configure({ mode: 'serial' });

test('the author of a draft is not offered its approval, and is told why', async ({ page, request }) => {
  const draft = await ensureDraft(request);
  await signIn(page, 'A. Novak');

  await page.getByRole('link', { name: 'Versions' }).click();
  await page.getByRole('link', { name: `Version ${draft}`, exact: true }).click();

  await expect(page.getByRole('heading', { name: 'Waiting for another administrator' })).toBeVisible();
  await expect(page.getByText('You wrote this version, so you cannot approve it')).toBeVisible();
  await expect(page.getByRole('button', { name: /Approve/ })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Reject' })).toHaveCount(0);
});

test('a second administrator reviews what changed, approves, and the findings list follows', async ({ page, request }) => {
  const draft = await ensureDraft(request);
  await signIn(page, 'B. Silva');

  await page.getByRole('link', { name: `Review version ${draft}` }).click();
  await expect(page.getByRole('heading', { level: 1 })).toContainText(`Version ${draft}`);
  const changes = page.getByRole('region', { name: /What changed since the version in force/ });
  await expect(changes).toContainText('3 types changed · 0 added · 0 removed');
  for (const code of ['VAL.001', 'ORG.001', 'QTY.001']) {
    await expect(changes.getByRole('link', { name: code })).toBeVisible();
  }
  await expect(changes).toContainText('Name (French)');
  await expect(changes).toContainText('Search words (English)');
  await expect(changes).toContainText(/Field (added|removed)\s*Container number/);

  await changes.getByRole('link', { name: 'QTY.001' }).click();
  await expect(page.getByRole('heading', { level: 2, name: /Quantity short/ })).toBeFocused();

  await page.getByRole('button', { name: `Approve version ${draft}` }).click();
  await expect(page.getByText(`Version ${draft} is approved and now in force.`)).toBeVisible();
  await expect(page.getByRole('heading', { name: 'This version is in force' })).toBeFocused();

  await page.getByRole('link', { name: 'Findings list' }).click();
  const facts = page.getByLabel('About the version in force');
  await expect(facts.locator('dd').first()).toHaveText(String(draft));
  await expect(facts).toContainText('admin-b');
});
