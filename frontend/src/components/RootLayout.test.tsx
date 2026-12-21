// @vitest-environment jsdom
import { cleanup, fireEvent, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';

import { useAuthStore } from '../store/authStore';
import { useThemeStore, watchTheme } from '../store/themeStore';
import { useUiStore } from '../store/uiStore';
import { mockApi, renderAt, signIn } from '../test/render';

afterEach(() => {
  cleanup();
  useAuthStore.setState({ tokens: null });
  useThemeStore.getState().setTheme('system');
  useUiStore.setState(useUiStore.getInitialState(), true);
  vi.unstubAllGlobals();
});

it('switches the theme', () => {
  signIn();
  mockApi({});
  watchTheme();
  renderAt('/chat');

  fireEvent.change(screen.getByLabelText('Theme'), { target: { value: 'dark' } });
  expect(document.documentElement.classList.contains('dark')).toBe(true);

  fireEvent.change(screen.getByLabelText('Theme'), { target: { value: 'light' } });
  expect(document.documentElement.classList.contains('dark')).toBe(false);
});

it('closes the sidebar after a choice on a small screen', () => {
  vi.stubGlobal('matchMedia', () => ({ matches: false }));
  signIn();
  mockApi({});
  renderAt('/chat');
  useUiStore.setState({ sidebarOpen: false });

  fireEvent.click(screen.getByRole('button', { name: 'Menu' }));
  fireEvent.click(screen.getByRole('link', { name: 'Settings' }));

  expect(useUiStore.getState().sidebarOpen).toBe(false);
});
