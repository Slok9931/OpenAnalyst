import { useAuthStore } from '../store/authStore';
import { API_URL } from './config';
import { toApiError } from './errors';

// A 401 from these means bad credentials, not an expired access token.
const NO_AUTH_PATHS = ['/api/v1/demo', '/api/v1/auth/options', '/api/v1/auth/register', '/api/v1/auth/login', '/api/v1/auth/refresh'];

let refreshing: Promise<void> | null = null;

async function refreshTokens(staleAccessToken: string): Promise<void> {
  // Another tab may have refreshed already; refresh tokens only work once.
  await useAuthStore.persist?.rehydrate();
  const { tokens, setTokens, clearTokens } = useAuthStore.getState();
  if (!tokens || tokens.accessToken !== staleAccessToken) return;

  const response = await fetch(`${API_URL}/api/v1/auth/refresh`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ refresh_token: tokens.refreshToken }),
  });
  if (response.status === 401) return clearTokens();
  // Keep the session on rate limits and server errors.
  if (!response.ok) throw await toApiError(response);

  const body = (await response.json()) as { access_token: string; refresh_token: string };
  setTokens({ accessToken: body.access_token, refreshToken: body.refresh_token });
}

export function refreshOnce(staleAccessToken: string): Promise<void> {
  refreshing ??= (async () => {
    // The lock stops two tabs from spending the same refresh token.
    const locks = globalThis.navigator?.locks;
    if (locks) {
      await locks.request('openanalyst.refresh', () => refreshTokens(staleAccessToken));
    } else {
      await refreshTokens(staleAccessToken);
    }
  })().finally(() => {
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
