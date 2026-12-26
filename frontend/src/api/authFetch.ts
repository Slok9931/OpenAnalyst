import { useAuthStore } from '../store/authStore';
import { API_URL } from './config';
import { toApiError } from './errors';

// A 401 from these means bad credentials, not an expired access token.
const NO_AUTH_PATHS = ['/api/v1/demo', '/api/v1/auth/options', '/api/v1/auth/register', '/api/v1/auth/login', '/api/v1/auth/refresh', '/api/v1/auth/logout'];

let refreshing: Promise<void> | null = null;

/** One tab at a time may change the session cookie, which all tabs share. */
export async function withSessionLock<T>(work: () => Promise<T>): Promise<T> {
  const locks = globalThis.navigator?.locks;
  return locks ? await locks.request('openanalyst.refresh', work) : await work();
}

async function refreshTokens(staleAccessToken: string): Promise<void> {
  if (useAuthStore.getState().tokens?.accessToken !== staleAccessToken) return;

  const response = await fetch(`${API_URL}/api/v1/auth/refresh`, { method: 'POST', credentials: 'include' });
  // Signed out in the meantime.
  if (useAuthStore.getState().tokens?.accessToken !== staleAccessToken) return;
  if (response.status === 401) return useAuthStore.getState().clearTokens();
  // Keep the session on rate limits and server errors.
  if (!response.ok) throw await toApiError(response);

  const body = (await response.json()) as { access_token: string };
  useAuthStore.getState().renew(body.access_token);
}

export function refreshOnce(staleAccessToken: string): Promise<void> {
  refreshing ??= withSessionLock(() => refreshTokens(staleAccessToken)).finally(() => {
    refreshing = null;
  });
  return refreshing;
}

function send(request: Request, accessToken: string | undefined): Promise<Response> {
  if (accessToken) request.headers.set('Authorization', `Bearer ${accessToken}`);
  return fetch(request);
}

/** fetch that adds the access token, refreshes it once on 401 and throws ApiError. */
export async function authFetch(request: Request): Promise<Response> {
  const usesAuth = !NO_AUTH_PATHS.some((path) => new URL(request.url).pathname.endsWith(path));
  // After a reload there is a session, but no access token yet.
  if (usesAuth && useAuthStore.getState().tokens?.accessToken === '') await refreshOnce('');
  const accessToken = usesAuth ? useAuthStore.getState().tokens?.accessToken : undefined;
  // A request body can be read only once, so copy it before the first attempt.
  const retry = accessToken ? request.clone() : null;

  let response = await send(request, accessToken);
  if (response.status === 401 && retry && accessToken) {
    await refreshOnce(accessToken);
    const newToken = useAuthStore.getState().tokens?.accessToken;
    if (newToken) response = await send(retry, newToken);
  }
  if (!response.ok) throw await toApiError(response);
  return response;
}
