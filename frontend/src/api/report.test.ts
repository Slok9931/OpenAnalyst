import { beforeEach, expect, test, vi } from 'vitest';

const post = vi.hoisted(() => vi.fn(() => Promise.resolve({})));
vi.mock('./client', () => ({ api: { POST: post } }));
const session = vi.hoisted(() => ({ tokens: { accessToken: 'a' } as object | null }));
vi.mock('../store/authStore', () => ({ useAuthStore: { getState: () => session } }));

beforeEach(() => { vi.stubGlobal('window', { location: { pathname: '/usage', search: '?q=private' } }); post.mockClear(); });

test('reports an error once, with the path but not the query', async () => {
  const { reportError } = await import('./report');
  const error = new Error('boom');
  reportError(error);
  reportError(error);
  expect(post).toHaveBeenCalledTimes(1);
  expect(post).toHaveBeenCalledWith('/api/v1/client-errors', { body: { message: 'boom', stack: error.stack, path: '/usage' } });
});

test('stays quiet without a session', async () => {
  const { reportError } = await import('./report');
  session.tokens = null;
  reportError(new Error('other'));
  expect(post).not.toHaveBeenCalled();
});
