import { expect, it } from 'vitest';

import { agreement } from './ComparePage';

const names = ['A', 'B', 'C'];

it('names the models that agree', () => {
  expect(agreement(names, [[0, 2], [1]], 0)).toBe('Same result as C');
  expect(agreement(names, [[0, 2], [1]], 1)).toBe('Different result');
  expect(agreement(names, [[0, 1, 2]], 1)).toBe('Same result as A and C');
});

it('says nothing about a failed model or a single result', () => {
  expect(agreement(names, [[0, 2]], 1)).toBeNull();
  expect(agreement(names, [[0]], 0)).toBeNull();
});
