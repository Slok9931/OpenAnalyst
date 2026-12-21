// @vitest-environment jsdom
import { QueryClient } from '@tanstack/react-query';
import { expect, it } from 'vitest';

import { watchSession } from './session';
import { useAuthStore } from './store/authStore';
import { useUploadStore } from './store/uploadStore';

it('drops cached data and uploads on sign out', () => {
  const queryClient = new QueryClient();
  watchSession(queryClient);
  useAuthStore.setState({ tokens: { accessToken: 'a', refreshToken: 'r' } });
  queryClient.setQueryData(['datasets'], { total: 1 });
  useUploadStore.setState({ uploads: [{ id: '1', name: 'a.csv', status: 'done', progress: 100 }] });

  useAuthStore.getState().clearTokens();

  expect(queryClient.getQueryData(['datasets'])).toBeUndefined();
  expect(useUploadStore.getState().uploads).toEqual([]);
});
