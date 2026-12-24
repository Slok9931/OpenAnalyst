import { expect, test } from '@playwright/test';

import { openDataset, signUp, upload } from './app';

test('a page says when the server cannot be reached, and recovers', async ({ page, context }) => {
  test.slow();
  await signUp(page);
  await context.route('**/api/v1/**', (route) => route.abort());
  await page.goto('/dashboards');
  const alert = page.getByRole('main').getByRole('alert');
  await expect(alert).toContainText('Cannot reach the server', { timeout: 15_000 });

  await context.unroute('**/api/v1/**');
  await alert.getByRole('button', { name: 'Try again' }).click();
  await expect(alert).toHaveCount(0);
  await expect(page.getByLabel('Name of the new dashboard')).toBeVisible();
});

test('empty and broken files get a reason', async ({ page }) => {
  await signUp(page);
  await upload(page, 'headings.csv', 'region,amount\n');
  await openDataset(page, 'headings');
  await expect(page.getByText('This dataset has columns but no rows')).toBeVisible();

  await page.goto('/datasets');
  const file = { name: 'broken.csv', mimeType: 'text/csv', buffer: Buffer.from('a,b\n1,2\n3,4,5,6\n') };
  await page.getByLabel('Upload datasets').setInputFiles(file);
  await expect(page.getByText('CSV row 3 has more fields than the detected columns')).toBeVisible();
});
