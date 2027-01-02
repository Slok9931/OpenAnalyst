import { readFile } from 'node:fs/promises';
import { gzipSync } from 'node:zlib';

import { expect, type Page, test } from '@playwright/test';

import { addModel, ask, openDataset, ORDERS, QUESTION, signUp, upload } from './app';

/** Starts a download and gives back the text of the file. */
async function save(page: Page, item: string) {
  await page.getByRole('button', { name: 'Export' }).click();
  const [file] = await Promise.all([page.waitForEvent('download'), page.getByRole('menuitem', { name: item }).click()]);
  return { name: file.suggestedFilename(), text: await readFile(await file.path(), 'utf8') };
}

test('a gzip CSV upload opens under its original dataset name', async ({ page }) => {
  await signUp(page);
  await page.goto('/datasets');
  const input = page.getByLabel('Upload datasets');
  await expect(input).toHaveAttribute('accept', /\.csv\.gz/);
  await input.setInputFiles({ name: 'daily.orders.csv.gz', mimeType: 'application/gzip', buffer: gzipSync(ORDERS) });
  await expect(page.getByRole('link', { name: 'Show insights' })).toBeVisible();
  await openDataset(page, 'daily.orders');
});

test('a new user signs up, uploads a file, adds a key, asks and exports', async ({ page, browser }) => {
  test.slow();
  await signUp(page);

  await upload(page, 'orders.csv', ORDERS);
  await page.getByRole('link', { name: 'Show insights' }).click();
  await expect(page.getByText('Calculated from')).toBeVisible();

  await addModel(page);

  await openDataset(page, 'orders');
  await ask(page, QUESTION);
  const conversation = page.getByRole('region', { name: 'Conversation' });
  await expect(conversation.getByText(/The highest total is/)).toContainText('300');
  await expect(conversation.getByRole('img', { name: /^Chart for/ })).toHaveAccessibleDescription('Bar chart. North: 300, South: 120, West: 80.');

  await page.getByRole('button', { name: 'Table', exact: true }).click();
  await expect(conversation.getByRole('row')).toHaveText(['regiontotal', 'North300', 'South120', 'West80']);

  await test.step('change the SQL and run it again', async () => {
    await page.getByRole('button', { name: 'SQL', exact: true }).click();
    await page.getByLabel('SQL', { exact: true }).last().fill("SELECT region, SUM(amount) AS total FROM dataset WHERE region <> 'West' GROUP BY region ORDER BY total DESC");
    await page.getByRole('button', { name: 'Run' }).click();
    await expect(conversation.getByText('2 rows', { exact: true })).toBeVisible();
  });

  // Exports hold the conversation as it was saved, so without the trial query above.
  await test.step('export the conversation', async () => {
    const notebook = await save(page, 'Jupyter notebook (.ipynb)');
    expect(notebook.name).toMatch(/\.ipynb$/);
    const cells = JSON.stringify(JSON.parse(notebook.text).cells);
    for (const part of [QUESTION, 'SUM(', 'North']) expect(cells).toContain(part);
    expect((await save(page, 'Python script (.py)')).text).toContain('dataset');
    expect((await save(page, 'Report (.html)')).text).toContain(QUESTION);
  });

  await test.step('pin the answer and share the dashboard', async () => {
    await page.getByRole('button', { name: 'Pin' }).click();
    await page.getByRole('menuitem', { name: 'New dashboard' }).click();
    await page.getByRole('link', { name: 'My dashboard' }).click();
    await expect(page.getByRole('img', { name: /^Chart:/ })).toHaveAccessibleDescription('Bar chart. North: 300, South: 120.');

    await page.getByRole('button', { name: 'Share' }).click();
    await page.getByRole('button', { name: 'Create link' }).click();
    const link = await page.getByLabel('Link', { exact: true }).inputValue();

    // Someone without an account opens the link, and it stops working once it is revoked.
    const visitor = await (await browser.newContext()).newPage();
    await visitor.goto(link);
    await expect(visitor.getByRole('heading', { name: 'My dashboard' })).toBeVisible();
    await expect(visitor.getByRole('img', { name: /^Chart:/ })).toBeVisible();
    await expect(visitor.getByText('SELECT')).toHaveCount(0);
    await page.getByRole('button', { name: 'Revoke' }).click();
    await expect(page.getByText('Links that work now')).toHaveCount(0);
    await visitor.reload();
    await expect(visitor.getByRole('main').getByRole('alert')).toBeVisible();
    await visitor.context().close();
  });
});

test('an answer joins two datasets, and still does when it is rerun, reopened and pinned', async ({ page }) => {
  await signUp(page);
  await upload(page, 'cities.csv', 'region,country\nNorth,Norway\nSouth,Spain\nWest,Spain');
  await upload(page, 'orders.csv', ORDERS);
  await addModel(page);
  await openDataset(page, 'orders');

  await page.getByRole('button', { name: 'Combine with other datasets' }).click();
  await page.getByRole('menuitemcheckbox', { name: 'cities' }).click();
  await page.keyboard.press('Escape');
  await ask(page, 'What is the total amount for each country?');

  const conversation = page.getByRole('region', { name: 'Conversation' });
  const chart = conversation.getByRole('img', { name: /^Chart for/ });
  await expect(chart).toHaveAccessibleDescription('Bar chart. Norway: 300, Spain: 200.');

  await page.reload();
  await expect(chart).toHaveAccessibleDescription('Bar chart. Norway: 300, Spain: 200.');
  await expect(page.getByRole('button', { name: 'Combine with other datasets' })).toContainText('cities');
  await page.getByRole('button', { name: 'SQL', exact: true }).click();
  await page.getByRole('button', { name: 'Run' }).click();
  await expect(chart).toHaveAccessibleDescription('Bar chart. Norway: 300, Spain: 200.');

  await page.getByRole('button', { name: 'Pin' }).click();
  await page.getByRole('menuitem', { name: 'New dashboard' }).click();
  await page.getByRole('link', { name: 'My dashboard' }).click();
  await expect(page.getByRole('img', { name: /^Chart:/ })).toHaveAccessibleDescription('Bar chart. Norway: 300, Spain: 200.');
});

test('a vague question is answered with choices, and a choice gets an answer', async ({ page }) => {
  await signUp(page);
  await upload(page, 'orders.csv', ORDERS);
  await addModel(page);
  await openDataset(page, 'orders');

  await ask(page, 'Which region is best?');
  await expect(page.getByText('What should "best" mean here?')).toBeVisible();
  await page.getByRole('button', { name: 'Highest total amount' }).click();

  const conversation = page.getByRole('region', { name: 'Conversation' });
  await expect(conversation.getByRole('img', { name: /^Chart for/ })).toHaveAccessibleDescription('Bar chart. North: 300, South: 120, West: 80.');
});
