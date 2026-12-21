import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render } from '@testing-library/react';
import { createMemoryRouter, RouterProvider } from 'react-router';
import { vi } from 'vitest';

import { routes } from '../routes';
import { useAuthStore } from '../store/authStore';

/** Render the whole app at a path, without retries so errors show at once. */
export function renderAt(path: string) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return { router, queryClient };
}

export function signIn() {
  useAuthStore.setState({ tokens: { accessToken: 'a', refreshToken: 'r' } });
}

/** Answer API requests by the end of their path. Returns the requests made. */
export function mockApi(answers: Record<string, { status?: number; body?: unknown }>) {
  const requests: Request[] = [];
  vi.stubGlobal('fetch', async (request: Request) => {
    requests.push(request);
    const path = new URL(request.url).pathname;
    const key = Object.keys(answers).find((suffix) => path.endsWith(suffix));
    const { status = 200, body = {} } = key ? answers[key] : { status: 404 };
    return new Response(status === 204 ? null : JSON.stringify(body), { status });
  });
  return requests;
}
