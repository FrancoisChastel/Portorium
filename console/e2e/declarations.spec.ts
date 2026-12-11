import { expect, test } from '@playwright/test';
import { decideWaiting, signIn } from './support';

/**
 * The journeys of phase C1: the declaration at the centre. Each journey that opens an inspection
 * first has the connector decide a declaration of its own, so they can be replayed.
 */

test('an officer starts the next declaration waiting, the oldest first', async ({ page, request }) => {
  await decideWaiting(request);
  await signIn(page, 'M. Okafor');

  const waiting = page.getByRole('list', { name: 'Waiting for an inspection' });
  const oldest = (await waiting.getByRole('link').first().locator('.mono').textContent()) ?? '';
  await expect(waiting).not.toContainText(/reason|point to check/i);
  await page.getByRole('button', { name: /Start next/ }).click();

  await expect(page).toHaveURL(/\/inspections\/[0-9a-f-]{36}$/);
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(`Inspection of ${oldest}`);
  await page.getByRole('link', { name: 'Back to the declaration' }).click();
  await expect(page.getByRole('region', { name: 'Inspection' })).toContainText(/You are inspecting it, on version \d+\./);
  await expect(page.getByRole('link', { name: 'Continue the inspection' })).toBeVisible();
});

test('an officer opens a declaration directly, with a reason, using the keyboard only', async ({ page, request }) => {
  const id = await decideWaiting(request);
  await signIn(page, 'M. Okafor');
  await page.goto(`declarations/${id}`);

  await expect(page.getByRole('region', { name: 'Check the declaration against its supporting documents' })).toContainText(
    'Orange channel',
  );
  const trigger = page.getByRole('button', { name: 'Inspect this declaration' });
  await trigger.focus();
  await page.keyboard.press('Enter');

  const dialog = page.getByRole('dialog', { name: `Inspect ${id} now?` });
  await expect(dialog.getByRole('radio', { name: 'The declarant is here' })).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(dialog.getByRole('button', { name: /Start the inspection/ })).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(dialog.getByText('Choose a reason.')).toBeVisible();

  await dialog.getByRole('radio', { name: 'The declarant is here' }).focus();
  await page.keyboard.press('Space');
  await page.keyboard.press('Tab');
  await page.keyboard.press('Enter');

  await expect(page).toHaveURL(/\/inspections\//);
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(`Inspection of ${id}`);
});

test('the dialog closes with Escape and gives the focus back', async ({ page, request }) => {
  const id = await decideWaiting(request);
  await signIn(page, 'M. Okafor');
  await page.goto(`declarations/${id}`);

  const trigger = page.getByRole('button', { name: 'Inspect this declaration' });
  await trigger.click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await page.keyboard.press('Escape');

  await expect(page.getByRole('dialog')).toBeHidden();
  await expect(trigger).toBeFocused();
});

test('an auditor sees how the decision was made, the draw included, and no officer action', async ({ page }) => {
  await signIn(page, 'E. Dubois');
  await page.goto('declarations/DEV-2026-000301');

  const details = page.getByRole('region', { name: 'How the decision was made' });
  await expect(details).toContainText('Picked for a random check');
  // Version 2 is held at the control version 1 was given (ADR 0015): its own outcome is apart.
  await expect(details).toContainText('Raised to the control given to version 1, which stands.');
  await expect(details).toContainText('Its own outcome without random selection');
  await expect(page.getByRole('region', { name: 'What to check' })).toContainText('Control stands since version 1.');
  await expect(page.getByRole('button', { name: 'Inspect this declaration' })).toHaveCount(0);
});

test('an officer never sees how the decision was made', async ({ page }) => {
  await signIn(page, 'M. Okafor');
  await page.goto('declarations/DEV-2026-000302');

  await expect(page.getByRole('region', { name: 'What to check' })).toBeVisible();
  await expect(page.getByRole('region', { name: 'How the decision was made' })).toHaveCount(0);
  await expect(page.locator('main')).not.toContainText(/random|baseline/i);
});

test('search finds a declaration by its number, peeks at it and opens it, from the keyboard', async ({ page }) => {
  await signIn(page, 'M. Okafor');

  await page.keyboard.press('ControlOrMeta+k');
  const dialog = page.getByRole('dialog', { name: 'Find a declaration' });
  const field = dialog.getByRole('combobox', { name: 'Declaration number' });
  await expect(field).toBeFocused();
  await page.keyboard.type('dev-2026-00030');

  const options = dialog.getByRole('option');
  await expect(options.first()).toContainText('DEV-2026-000301');
  await expect(dialog.getByRole('status')).toContainText('declarations found');
  await page.keyboard.press('ArrowDown');
  await expect(dialog.getByRole('option', { selected: true })).toContainText('DEV-2026-000302');
  const peek = dialog.getByRole('complementary', { name: 'DEV-2026-000302' });
  await expect(peek).toContainText('Leather footwear');
  await expect(peek).not.toContainText('Harbour Trading Ltd');

  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(/\/declarations\/DEV-2026-000302$/);
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(/DEV-2026-000302/);
  await expect(page.getByRole('heading', { level: 1 })).toBeFocused();
});
