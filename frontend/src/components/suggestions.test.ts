import { expect, test } from 'vitest';

import { suggestQuestions } from './suggestions';

const column = (name: string, semantic_type: 'id' | 'datetime' | 'category' | 'currency' | 'text', distinct_count = 5, null_count = 0) =>
  ({ name, semantic_type, distinct_count, null_count });

test('suggests questions from the columns of the dataset', () => {
  expect(suggestQuestions([
    column('order_id', 'id'), column('order_date', 'datetime'), column('region', 'category'),
    column('channel', 'category'), column('unit_price', 'currency'), column('discount', 'currency', 4, 12),
  ])).toEqual([
    'Average unit price by region', 'Show unit price by month', 'Which channel appears most often?', 'Which rows have a missing discount?',
  ]);
});

test('leaves out columns with one value or too many, and always suggests something', () => {
  expect(suggestQuestions([column('country', 'category', 1), column('city', 'category', 900)])).toEqual(['How many rows are there?']);
});
