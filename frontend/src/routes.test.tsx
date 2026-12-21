// @vitest-environment jsdom
import { QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { createMemoryRouter, RouterProvider } from 'react-router';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { createQueryClient } from './api/queryClient';
import { routes } from './routes';
import { useAuthStore } from './store/authStore';

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(
    <QueryClientProvider client={createQueryClient()}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
}

afterEach(() => {
  cleanup();
  useAuthStore.setState({ tokens: null });
  vi.unstubAllGlobals();
});

describe('routes', () => {
  it('sends signed-out users to login, then back to the page they asked for', async () => {
    vi.stubGlobal('fetch', async (request: Request) =>
      request.url.endsWith('/auth/login')
        ? json({ access_token: 'a', refresh_token: 'r' })
        : json({ email: 'a@b.co' }),
    );
    renderAt('/settings');

    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'a@b.co' } });
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'password1' } });
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }));

    expect(await screen.findByText('Signed in as a@b.co')).toBeTruthy();
  });

  it('shows the server message when login fails', async () => {
    vi.stubGlobal('fetch', async () =>
      json({ error: { code: 'http_error', message: 'Invalid email or password' } }, 401),
    );
    renderAt('/login');

    fireEvent.submit(screen.getByRole('button', { name: 'Sign in' }).closest('form')!);

    expect((await screen.findByRole('alert')).textContent).toBe('Invalid email or password');
  });

  it('lists datasets for a signed-in user', async () => {
    const item = { id: '1', name: 'sales', original_filename: 'sales.csv' };
    vi.stubGlobal('fetch', async () =>
      json({ items: [{ ...item, row_count: 3, column_count: 2 }], total: 1 }),
    );
    useAuthStore.setState({ tokens: { accessToken: 'a', refreshToken: 'r' } });
    renderAt('/');

    expect(await screen.findByRole('link', { name: 'sales' })).toBeTruthy();
  });
});
