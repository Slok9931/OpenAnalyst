// @vitest-environment jsdom
import { QueryClient } from '@tanstack/react-query';
import { beforeEach, expect, it, vi } from 'vitest';

import { watchSession } from './session';
import { SESSION_MARK, useAuthStore } from './store/authStore';
import { useUploadStore } from './store/uploadStore';

beforeEach(() => {
  localStorage.clear();
  useAuthStore.setState({ tokens: null });
});

it('drops cached data and uploads on sign out', () => {
  const queryClient = new QueryClient();
  watchSession(queryClient);
  useAuthStore.setState({ tokens: { accessToken: 'a' } });
  queryClient.setQueryData(['datasets'], { total: 1 });
  useUploadStore.setState({ uploads: [{ id: '1', name: 'a.csv', status: 'done', progress: 100 }] });

  useAuthStore.getState().clearTokens();

  expect(queryClient.getQueryData(['datasets'])).toBeUndefined();
  expect(useUploadStore.getState().uploads).toEqual([]);
});

it('keeps no token in the browser, only a mark that is new for each sign-in', () => {
  const { signIn, renew, clearTokens } = useAuthStore.getState();
  signIn('secret-token');
  const first = localStorage.getItem(SESSION_MARK);
  renew('second-secret-token');

  expect(JSON.stringify({ ...localStorage })).not.toContain('secret');
  expect(localStorage.getItem(SESSION_MARK)).toBe(first);
  signIn('secret-token');
  expect(localStorage.getItem(SESSION_MARK)).not.toBe(first);
  clearTokens();
  expect(localStorage.getItem(SESSION_MARK)).toBeNull();
});

it('removes the tokens that older versions saved, and stays signed in after a reload', async () => {
  localStorage.setItem('openanalyst.auth', '{"state":{"tokens":{"refreshToken":"old"}}}');
  localStorage.setItem(SESSION_MARK, 'mark');
  vi.resetModules();
  const fresh = await import('./store/authStore');

  expect(localStorage.getItem('openanalyst.auth')).toBeNull();
  expect(fresh.useAuthStore.getState().tokens).toEqual({ accessToken: '' });
});

it('follows sign in and sign out of another tab', () => {
  watchSession(new QueryClient());
  const change = (newValue: string | null) => window.dispatchEvent(new StorageEvent('storage', { key: SESSION_MARK, newValue }));

  change('mark');
  expect(useAuthStore.getState().tokens).toEqual({ accessToken: '' });
  change(null);
  expect(useAuthStore.getState().tokens).toBeNull();
});
