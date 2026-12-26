import { withSessionLock } from './api/authFetch';
import { api } from './api/client';
import { useAuthStore } from './store/authStore';

export async function signOut() {
  const { tokens, clearTokens } = useAuthStore.getState();
  clearTokens();
  // After a renewal that is still running, which would bring the cookie back.
  if (tokens) await withSessionLock(() => api.POST('/api/v1/auth/logout')).catch(() => undefined);
}
