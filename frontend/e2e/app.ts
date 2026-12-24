import { randomUUID } from 'node:crypto';

import { expect, type Page } from '@playwright/test';

export const PASSWORD = 'Made-up-pass-1';
// North 300, South 120, West 80, in 12 rows because insights need at least 10.
const amounts = { North: [30, 45, 60, 75, 90], South: [15, 25, 35, 45], West: [20, 25, 35] };
export const ORDERS = ['region,amount', ...Object.entries(amounts).flatMap(([region, all]) => all.map((n) => `${region},${n}`))].join('\n');
export const QUESTION = 'What is the total amount for each region?';

export async function signUp(page: Page) {
  const email = `${randomUUID()}@example.com`;
  await page.goto('/register');
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Password', { exact: true }).fill(PASSWORD);
  await page.getByRole('button', { name: 'Create account' }).click();
  await page.waitForURL('**/home');
  return email;
}

export async function upload(page: Page, name: string, text: string) {
  await page.goto('/datasets');
  await page.getByLabel('Upload datasets').setInputFiles({ name, mimeType: 'text/csv', buffer: Buffer.from(text) });
  await expect(page.getByRole('link', { name: 'Show insights' })).toBeVisible();
}

export async function addModel(page: Page) {
  await page.goto('/settings?tab=providers');
  await page.getByRole('combobox', { name: 'Provider' }).click();
  await page.getByRole('option', { name: /OpenAI.compatible/i }).click();
  await page.getByLabel('Name (optional)').fill('Test model');
  await page.locator('#model').fill('demo-analyst');
  await page.getByLabel(/^API key/).fill('made-up-key');
  await page.getByLabel('Base URL').fill(process.env.E2E_MODEL_URL!);
  await page.getByRole('button', { name: 'Test connection' }).click();
  await expect(page.getByText(/^Connected in/)).toBeVisible();
  await page.getByRole('button', { name: 'Save provider' }).click();
  await expect(page.getByText('Test model')).toBeVisible();
}

/** Opens the newest dataset from the list. */
export async function openDataset(page: Page, name: string) {
  await page.goto('/datasets');
  await page.getByRole('main').getByRole('link', { name, exact: true }).click();
  await expect(page.getByRole('heading', { level: 1, name })).toBeVisible();
}

export async function ask(page: Page, question: string) {
  await page.getByLabel('Question').fill(question);
  await page.keyboard.press('Enter');
  await expect(page.getByRole('heading', { name: question })).toBeVisible();
}
