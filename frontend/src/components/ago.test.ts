import { expect, test } from 'vitest';

import { ago } from './ago';

const now = Date.UTC(2026, 0, 10, 12);

test('says how long ago something was', () => {
  expect(ago('2026-01-10T11:59:40Z', now)).toBe('just now');
  expect(ago('2026-01-10T10:00:00+00:00', now)).toBe('2 hours ago');
  expect(ago('2026-01-09T11:00:00', now)).toBe('yesterday');
});
