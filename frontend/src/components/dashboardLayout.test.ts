import { expect, it } from 'vitest';

import type { DashboardItem } from '../hooks/useDashboards';
import { moveItem, toLayout } from './dashboardLayout';

const items = ['a', 'b', 'c'].map((id) => ({ id, title: id.toUpperCase(), width: 1, sql: 'x' }) as DashboardItem);

it('moves an item in both directions', () => {
  expect(moveItem(items, 'a', 'c')?.map((i) => i.id)).toEqual(['b', 'c', 'a']);
  expect(moveItem(items, 'c', 'a')?.map((i) => i.id)).toEqual(['c', 'a', 'b']);
  expect(items.map((i) => i.id)).toEqual(['a', 'b', 'c']);
});

it('ignores a drop outside the grid or on itself', () => {
  expect(moveItem(items, 'a', undefined)).toBeNull();
  expect(moveItem(items, 'a', 'a')).toBeNull();
});

it('sends only what the layout holds', () => {
  expect(toLayout(items)[0]).toEqual({ id: 'a', title: 'A', width: 1 });
});
