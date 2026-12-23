import { api } from './api/client';
import { useAuthStore } from './store/authStore';

export async function signOut() {
  const { tokens, clearTokens } = useAuthStore.getState();
  clearTokens();
  if (tokens) await api.POST('/api/v1/auth/logout', { body: { refresh_token: tokens.refreshToken } }).catch(() => undefined);
}
