import type { DashboardItem } from '../hooks/useDashboards';

/** The items with one moved to the place of another, or null if nothing changes. */
export function moveItem(items: DashboardItem[], from: string, to: string | undefined): DashboardItem[] | null {
  const start = items.findIndex((item) => item.id === from);
  const end = items.findIndex((item) => item.id === to);
  if (start < 0 || end < 0 || start === end) return null;
  const next = [...items];
  next.splice(end, 0, ...next.splice(start, 1));
  return next;
}

export const toLayout = (items: DashboardItem[]) =>
  items.map(({ id, title, width }) => ({ id, title, width }));
