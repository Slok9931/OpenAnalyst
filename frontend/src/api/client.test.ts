import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { useAuthStore } from '../store/authStore';
import { FakeXhr } from '../test/fakeXhr';
import { api } from './client';
import { uploadDataset } from './upload';

// The auth store looks for localStorage when it is imported, and Node has none.
const storage = vi.hoisted(() => {
  const items = new Map<string, string>();
  const storage = {
    getItem: (key: string) => items.get(key) ?? null,
    setItem: (key: string, value: string) => items.set(key, value),
    removeItem: (key: string) => items.delete(key),
  };
  vi.stubGlobal('localStorage', storage);
  return storage;
});

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });

const unauthorized = () =>
  json(401, { error: { code: 'unauthorized', message: 'Not authenticated' } });

const newTokens = () => json(200, { access_token: 'new', refresh_token: 'new-refresh' });

const fetchMock = vi.fn<(input: Request | string, init?: RequestInit) => Promise<Response>>();

/** Fake backend that accepts only the refreshed access token. */
function expiredSession(refresh: () => Response) {
  fetchMock.mockImplementation(async (input) => {
    if (typeof input === 'string') return refresh();
    return input.headers.get('Authorization') === 'Bearer new'
      ? json(200, { id: 'ok' })
      : unauthorized();
  });
}

const refreshCalls = () => fetchMock.mock.calls.filter(([input]) => typeof input === 'string');

beforeEach(() => {
  vi.stubGlobal('fetch', fetchMock);
  useAuthStore.setState({ tokens: { accessToken: 'old', refreshToken: 'old-refresh' } });
});

afterEach(() => {
  fetchMock.mockReset();
  vi.unstubAllGlobals();
});

describe('api client', () => {
  it('refreshes once for concurrent requests and retries them', async () => {
    expiredSession(newTokens);

    const results = await Promise.all([api.GET('/api/v1/auth/me'), api.GET('/api/v1/auth/me')]);

    expect(results.map((result) => result.response.status)).toEqual([200, 200]);
    expect(refreshCalls()).toHaveLength(1);
    expect(useAuthStore.getState().tokens?.refreshToken).toBe('new-refresh');
  });

  it('uses tokens that another tab already refreshed', async () => {
    expiredSession(newTokens);
    const stored = { tokens: { accessToken: 'new', refreshToken: 'new-refresh' } };
    fetchMock.mockImplementationOnce(async () => {
      storage.setItem('openanalyst.auth', JSON.stringify({ state: stored, version: 0 }));
      return unauthorized();
    });

    await api.GET('/api/v1/auth/me');

    expect(refreshCalls()).toHaveLength(0);
  });

  it('signs out when the refresh token is rejected', async () => {
    expiredSession(unauthorized);

    await expect(api.GET('/api/v1/auth/me')).rejects.toMatchObject({ status: 401 });
    expect(useAuthStore.getState().tokens).toBeNull();
  });

  it('keeps the session when refreshing fails on the server', async () => {
    expiredSession(() => json(500, { error: { code: 'internal_error', message: 'Oops' } }));

    await expect(api.GET('/api/v1/auth/me')).rejects.toMatchObject({ status: 500 });
    expect(useAuthStore.getState().tokens?.refreshToken).toBe('old-refresh');
  });

  it('does not refresh after a failed login', async () => {
    fetchMock.mockImplementation(async () => unauthorized());

    await expect(
      api.POST('/api/v1/auth/login', { body: { email: 'a@b.co', password: 'password1' } }),
    ).rejects.toMatchObject({ name: 'ApiError', code: 'unauthorized' });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('refreshes and resends an upload rejected with 401', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXhr);
    fetchMock.mockImplementation(async (input) =>
      typeof input === 'string' ? newTokens() : json(200, {}),
    );

    const result = uploadDataset(new File(['a,b'], 'data.csv'));
    await vi.waitFor(() => expect(FakeXhr.sent).toHaveLength(1));
    FakeXhr.sent[0].respond(401, {});
    await vi.waitFor(() => expect(FakeXhr.sent).toHaveLength(2));
    FakeXhr.sent[1].respond(201, { id: 'ok' });

    await expect(result).resolves.toEqual({ id: 'ok' });
    expect(FakeXhr.sent[1].headers.Authorization).toBe('Bearer new');
    expect((FakeXhr.sent[1].body?.get('file') as File).name).toBe('data.csv');
  });
});
