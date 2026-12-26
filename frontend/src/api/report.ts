import { useAuthStore } from '../store/authStore';
import { api } from './client';

const seen = new Set<string>();

/** Tell our own server that a page broke, once for each error. Nothing the user typed is sent. */
export function reportError(error: unknown): void {
  const { message, stack = '' } = error instanceof Error ? error : { message: String(error) };
  if (seen.has(message) || seen.size >= 20 || !useAuthStore.getState().tokens) return;
  seen.add(message);
  const body = { message: message.slice(0, 2000), stack: stack.slice(0, 8000), path: window.location.pathname };
  void api.POST('/api/v1/client-errors', { body }).catch(() => undefined);
}

export function watchErrors(): void {
  window.addEventListener('error', (event) => { if (event.error) reportError(event.error); });
  window.addEventListener('unhandledrejection', (event) => {
    // A request that failed or was stopped is not a bug in the page.
    if (event.reason instanceof TypeError && /fetch|network|load failed/i.test(event.reason.message)) return;
    if (event.reason?.name !== 'AbortError' && event.reason?.name !== 'ApiError') reportError(event.reason);
  });
}
