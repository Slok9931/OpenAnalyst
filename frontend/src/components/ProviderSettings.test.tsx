// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';

import { useAuthStore } from '../store/authStore';
import { useProviderStore } from '../store/providerStore';
import { mockApi, renderAt, signIn } from '../test/render';

const registry = (mode: 'browser' | 'server') => ({
  body: {
    key_storage_mode: mode,
    providers: [{ id: 'openai', display_name: 'OpenAI', requires_api_key: true }],
  },
});

function fill() {
  fireEvent.change(screen.getByLabelText('Model'), { target: { value: 'gpt-test' } });
  fireEvent.change(screen.getByLabelText('API key'), { target: { value: 'sk-secret' } });
}

afterEach(() => {
  cleanup();
  useAuthStore.setState({ tokens: null });
  useProviderStore.setState({ items: [] });
  vi.unstubAllGlobals();
});

it('browser mode: tests, saves and removes a key without storing it on the server', async () => {
  signIn();
  const requests = mockApi({
    '/providers': registry('browser'),
    '/providers/test': { body: { ok: true, latency_ms: 12 } },
  });
  renderAt('/settings');
  await screen.findByText(/stored unencrypted in this browser/);
  fill();

  fireEvent.click(screen.getByRole('button', { name: 'Test connection' }));
  expect(await screen.findByText('Connected in 12 ms')).toBeTruthy();
  const sent = requests.find((request) => request.url.endsWith('/providers/test'))!;
  expect(await sent.json()).toMatchObject({ provider: 'openai', api_key: 'sk-secret' });

  fireEvent.click(screen.getByRole('button', { name: 'Save provider' }));
  expect(await screen.findByText('openai · gpt-test · key saved')).toBeTruthy();
  expect(requests.some((request) => request.url.includes('/configs'))).toBe(false);

  fireEvent.click(screen.getByRole('button', { name: 'Remove OpenAI' }));
  expect(screen.getByText('No providers saved yet.')).toBeTruthy();
});

it('server mode: saves on the server and shows why a test failed', async () => {
  signIn();
  const saved = { id: 'c1', name: 'Work', provider: 'openai', model: 'gpt-test', has_api_key: true };
  const requests = mockApi({
    '/providers': registry('server'),
    '/providers/configs': { body: { items: [saved] } },
    '/providers/test': { body: { ok: false, error: { message: 'Invalid API key' } } },
  });
  renderAt('/settings');

  fireEvent.click(await screen.findByRole('button', { name: 'Test Work' }));
  expect(await screen.findByText('Invalid API key')).toBeTruthy();
  const tested = requests.find((request) => request.url.endsWith('/providers/test'))!;
  expect(await tested.json()).toEqual({ config_id: 'c1' });

  fill();
  fireEvent.click(screen.getByRole('button', { name: 'Save provider' }));
  await waitFor(() =>
    expect(requests.some((r) => r.method === 'POST' && r.url.endsWith('/configs'))).toBe(true),
  );
  expect(useProviderStore.getState().items).toEqual([]);
});
