import { expect, it } from 'vitest';

import { fileName } from './download';

it('reads the file name the server chose', () => {
  expect(fileName(`attachment; filename="a.py"; filename*=UTF-8''r%C3%A9gion%20x.py`, 'x')).toBe('région x.py');
  expect(fileName(null, 'export.py')).toBe('export.py');
});
