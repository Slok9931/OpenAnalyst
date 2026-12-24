import { expect, test } from 'vitest';

import { money, planRows } from './planText';

const free = { max_datasets: 5, max_dashboards: 3, max_upload_mb: 10, sharing: false, compare_models: false, database_import: false };

test('shows rupees from paise', () => {
  expect(money(499900, 'INR')).toBe('₹4,999');
  expect(money(49950, 'INR')).toBe('₹499.50');
});

test('lists only what differs on this server', () => {
  const rows = planRows(free, { ...free, max_datasets: null, sharing: true });
  expect(rows).toEqual([['Datasets', '5', 'Unlimited'], ['Share dashboards by link', 'No', 'Yes']]);
});
