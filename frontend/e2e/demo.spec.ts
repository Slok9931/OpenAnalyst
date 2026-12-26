import { expect, test } from '@playwright/test';

import { ask, openDataset } from './app';

test('a visitor can try the app without an account or a key', async ({ page }) => {
  await page.goto('/login');
  await page.getByRole('button', { name: 'Try the demo' }).click();
  await page.waitForURL('**/home');
  await expect(page.getByLabel('About this demo')).toContainText('not a language model');

  await openDataset(page, 'store_orders');
  await ask(page, 'Which region brings in the most revenue?');
  await expect(page.getByText(/The highest revenue is/)).toBeVisible();

  await page.goto('/dashboards');
  await page.getByRole('main').getByRole('link', { name: /Store overview/ }).click();
  await expect(page.getByText('Revenue by month')).toBeVisible();

  await page.goto('/settings');
  await expect(page.getByText(/Signed in as demo-/)).toBeVisible();
  await expect(page.getByRole('button', { name: 'Delete account' })).toHaveCount(0);
});

test('the demo notice leaves the question box on the screen', async ({ page }) => {
  await page.goto('/login');
  await page.getByRole('button', { name: 'Try the demo' }).click();
  await page.waitForURL('**/home');
  for (const width of [1200, 390]) {
    await page.setViewportSize({ width, height: 750 });
    await openDataset(page, 'store_orders');
    await expect(page.getByLabel('Question')).toBeInViewport({ ratio: 1 });
    await expect(page.getByRole('button', { name: /^(Ask|Send)/ })).toBeInViewport({ ratio: 1 });
  }
});
