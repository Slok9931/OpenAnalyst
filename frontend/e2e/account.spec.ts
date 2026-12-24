import { expect, test } from '@playwright/test';

import { openDataset, ORDERS, PASSWORD, signUp, upload } from './app';

test('pages need an account, and signing in brings the data back', async ({ page }) => {
  await page.goto('/datasets');
  await page.waitForURL('**/login');

  const email = await signUp(page);
  await upload(page, 'orders.csv', ORDERS);

  await page.goto('/settings');
  await page.getByRole('button', { name: 'Sign out' }).click();
  await page.waitForURL('**/login');

  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Password', { exact: true }).fill('not-the-password');
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByRole('main').getByRole('alert')).toBeVisible();

  await page.getByLabel('Password', { exact: true }).fill(PASSWORD);
  await page.getByRole('button', { name: 'Sign in' }).click();
  await page.waitForURL('**/home');
  await openDataset(page, 'orders');
});

test('one user cannot open the dataset of another', async ({ page, browser }) => {
  await signUp(page);
  await upload(page, 'orders.csv', ORDERS);
  await openDataset(page, 'orders');

  const other = await (await browser.newContext()).newPage();
  await signUp(other);
  await other.goto(page.url());
  await expect(other.getByRole('main').getByRole('alert')).toBeVisible();
  await expect(other.getByRole('heading', { name: 'orders' })).toHaveCount(0);
  await other.context().close();
});
