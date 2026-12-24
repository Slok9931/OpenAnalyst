import AxeBuilder from '@axe-core/playwright';
import { expect, type Page, test } from '@playwright/test';

import { openDataset, ORDERS, signUp, upload } from './app';

async function expectNoProblems(page: Page, where: string) {
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
  await expect(page.locator('[data-slot=skeleton]')).toHaveCount(0);
  const { violations } = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']).analyze();
  expect.soft(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.html).join(' ')}`), where).toEqual([]);
}

for (const colorScheme of ['light', 'dark'] as const) {
  test(`every page passes the automatic checks in ${colorScheme} mode`, async ({ page }) => {
    test.slow();
    await page.emulateMedia({ colorScheme, reducedMotion: 'reduce' });
    for (const path of ['/', '/login', '/register']) {
      await page.goto(path);
      await expectNoProblems(page, path);
    }
    await signUp(page);
    await upload(page, 'orders.csv', ORDERS);
    for (const path of ['/home', '/datasets', '/dashboards', '/metrics', '/compare', '/usage', '/settings', '/settings?tab=providers', '/nowhere']) {
      await page.goto(path);
      await expectNoProblems(page, path);
    }
    await openDataset(page, 'orders');
    for (const tab of await page.getByRole('tab').all()) {
      await tab.click();
      await expectNoProblems(page, (await tab.textContent())!);
    }
  });
}

test('the keyboard can skip the menu, and each page names itself', async ({ page }) => {
  await signUp(page);
  await page.goto('/usage');
  await expect(page).toHaveTitle('Usage | OpenAnalyst');
  await upload(page, 'orders.csv', ORDERS);
  await openDataset(page, 'orders');
  await expect(page).toHaveTitle('orders | OpenAnalyst');
  await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Usage' }).click();
  await expect(page).toHaveTitle('Usage | OpenAnalyst');
  // The second time the name is known at once.
  await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'orders' }).click();
  await expect(page).toHaveTitle('orders | OpenAnalyst');

  await page.goto('/usage');
  await page.keyboard.press('Tab');
  await expect(page.getByRole('link', { name: 'Skip to content' })).toBeFocused();
  await page.keyboard.press('Enter');
  await page.keyboard.press('Tab');
  expect(await page.evaluate(() => document.getElementById('content')!.contains(document.activeElement))).toBe(true);
});
