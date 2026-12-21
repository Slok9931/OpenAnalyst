// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { useAuthStore } from '../store/authStore';
import { useUiStore } from '../store/uiStore';
import { mockApi, renderAt, signIn } from '../test/render';

const failure = (status: number, message: string) => ({
  status,
  body: { error: { code: 'http_error', message } },
});

afterEach(() => {
  cleanup();
  useAuthStore.setState({ tokens: null });
  useUiStore.setState(useUiStore.getInitialState(), true);
  vi.unstubAllGlobals();
});

describe('register', () => {
  it('creates an account and opens the datasets page', async () => {
    const requests = mockApi({
      '/auth/register': { status: 201, body: { access_token: 'a', refresh_token: 'r' } },
      '/datasets': { body: { items: [], total: 0 } },
    });
    renderAt('/register');

    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'a@b.co' } });
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'password1' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create account' }));

    expect(await screen.findByText('No datasets yet.')).toBeTruthy();
    expect(await requests[0].json()).toEqual({ email: 'a@b.co', password: 'password1' });
  });
});

describe('layout', () => {
  it('hides and shows the sidebar', () => {
    signIn();
    renderAt('/chat');
    const menu = screen.getByRole('button', { name: 'Menu' });

    fireEvent.click(menu);
    expect(menu.getAttribute('aria-expanded')).toBe('false');
    expect(screen.queryByRole('navigation')).toBeNull();

    fireEvent.click(menu);
    expect(screen.getByRole('navigation')).toBeTruthy();
  });

  it('shows a not found page for unknown paths', () => {
    signIn();
    renderAt('/nope');

    expect(screen.getByRole('heading', { name: 'Page not found' })).toBeTruthy();
  });
});

describe('datasets', () => {
  it('shows the error when the list cannot be loaded', async () => {
    signIn();
    mockApi({ '/datasets': failure(500, 'Something broke') });
    renderAt('/datasets');

    expect((await screen.findByRole('alert')).textContent).toBe('Something broke');
  });

  it('shows details and switches between the data and profile tabs', async () => {
    signIn();
    mockApi({
      '/datasets/1': {
        body: { name: 'sales', original_filename: 'sales.csv', row_count: 1200, column_count: 3 },
      },
      '/preview': { body: { columns: [], rows: [], offset: 0, total_rows: 0 } },
    });
    renderAt('/datasets/1');

    expect(await screen.findByRole('heading', { name: 'sales' })).toBeTruthy();
    expect(await screen.findByText('No rows')).toBeTruthy();

    // Radix tabs select on mouse down, not on click.
    fireEvent.mouseDown(screen.getByRole('tab', { name: 'Profile' }));
    expect(screen.getByRole('tab', { name: 'Profile' }).getAttribute('aria-selected')).toBe('true');
    expect(screen.queryByText('No rows')).toBeNull();
  });

  it('says when a dataset does not exist', async () => {
    signIn();
    mockApi({ '/datasets/9': failure(404, 'Dataset not found') });
    renderAt('/datasets/9');

    expect((await screen.findByRole('alert')).textContent).toBe('Dataset not found');
  });
});

describe('settings', () => {
  it('signs out, tells the server and returns to login', async () => {
    signIn();
    const requests = mockApi({
      '/auth/me': { body: { email: 'a@b.co' } },
      '/health': { body: { status: 'ok' } },
      '/auth/logout': { status: 204 },
    });
    const { router } = renderAt('/settings');

    fireEvent.click(screen.getByRole('button', { name: 'Sign out' }));

    await waitFor(() => expect(router.state.location.pathname).toBe('/login'));
    expect(useAuthStore.getState().tokens).toBeNull();
    await waitFor(() =>
      expect(requests.some((request) => request.url.endsWith('/auth/logout'))).toBe(true),
    );
  });
});
