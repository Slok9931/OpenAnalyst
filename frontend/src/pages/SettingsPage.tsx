import { useQuery } from '@tanstack/react-query';

import { api } from '../api/client';
import { useHealth } from '../hooks/useHealth';
import { useAuthStore } from '../store/authStore';

export function SettingsPage() {
  const health = useHealth();
  const me = useQuery({
    queryKey: ['me'],
    queryFn: async ({ signal }) => (await api.GET('/api/v1/auth/me', { signal })).data!,
  });

  async function signOut() {
    const { tokens, clearTokens } = useAuthStore.getState();
    clearTokens();
    // Sign out locally even if the server cannot be told.
    if (tokens) {
      const body = { refresh_token: tokens.refreshToken };
      await api.POST('/api/v1/auth/logout', { body }).catch(() => undefined);
    }
  }

  return (
    <section className="space-y-3">
      <h1 className="text-2xl font-bold">Settings</h1>
      <p>Signed in as {me.data?.email ?? '…'}</p>
      <p role="status" className="text-sm text-slate-600">
        {health.isPending && 'Checking the API…'}
        {health.isError && 'Cannot reach the API.'}
        {health.isSuccess && `API status: ${health.data.status}`}
      </p>
      <p className="text-sm text-slate-600">Provider settings are coming soon.</p>
      <button
        type="button"
        onClick={signOut}
        className="rounded border border-slate-300 px-3 py-1 hover:bg-slate-100"
      >
        Sign out
      </button>
    </section>
  );
}
