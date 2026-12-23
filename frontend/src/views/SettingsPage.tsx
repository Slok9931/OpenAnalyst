'use client';
import { useTheme } from 'next-themes';
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { KeyRound, LogOut, Palette, UserRound } from 'lucide-react';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';

import { api } from '../api/client';
import { Page } from '../components/Page';
import { ProviderSettings } from '../components/ProviderSettings';
import { useHealth } from '../hooks/useHealth';
import { useAuthStore } from '../store/authStore';

const TABS = [['account', 'Account', UserRound], ['providers', 'Model providers', KeyRound], ['appearance', 'Appearance', Palette]] as const;
const THEMES = [['light', 'Light', 'bg-[#f3f5fa]'], ['dark', 'Dark', 'bg-[#080e1c]'], ['system', 'System', 'bg-[linear-gradient(105deg,#f3f5fa_50%,#080e1c_50%)]']] as const;

export function SettingsPage() {
  const health = useHealth();
  const me = useQuery({
    queryKey: ['me'],
    queryFn: async ({ signal }) => (await api.GET('/api/v1/auth/me', { signal })).data!,
  });

  async function signOut() {
    const { tokens, clearTokens } = useAuthStore.getState();
    clearTokens();
    // Sign out locally even if the server cannot be told.
    if (tokens) {
      const body = { refresh_token: tokens.refreshToken };
      await api.POST('/api/v1/auth/logout', { body }).catch(() => undefined);
    }
  }

  const { theme, setTheme } = useTheme();
  const [tab, setTab] = useState('account');
  const email = me.data?.email;

  return (
    <Page title="Settings" description="Your account, model providers and appearance.">
      <div className="grid items-start gap-8 md:grid-cols-[14rem_1fr]">
        <nav aria-label="Settings sections" className="flex gap-1 overflow-x-auto md:flex-col">
          {TABS.map(([id, label, Icon]) => (
            <button key={id} type="button" aria-current={tab === id ? 'page' : undefined} onClick={() => setTab(id)}
              className={`flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium whitespace-nowrap ${tab === id ? 'bg-primary text-primary-foreground' : 'hover:bg-muted'}`}>
              <Icon className="size-4" />{label}
            </button>
          ))}
        </nav>
        <div className="min-w-0">
          {tab === 'account' && (
            <div className="bg-card divide-y rounded-2xl border">
              <div className="flex items-center gap-4 p-6">
                <span className="bg-primary text-primary-foreground grid size-14 shrink-0 place-items-center rounded-full text-xl font-bold">{email?.[0].toUpperCase()}</span>
                <p className="min-w-0 font-semibold wrap-break-word">Signed in as {email ?? '…'}</p>
              </div>
              <div className="flex items-center justify-between gap-3 p-6 text-sm">
                <span>Server connection</span>
                <Badge role="status" variant={health.isError ? 'destructive' : 'secondary'}>{health.isPending ? 'Checking…' : health.isError ? 'Cannot reach the API.' : `API status: ${health.data.status}`}</Badge>
              </div>
              <div className="p-6"><Button variant="outline" size="lg" onClick={signOut}><LogOut />Sign out</Button></div>
            </div>
          )}
          {tab === 'providers' && <ProviderSettings />}
          {tab === 'appearance' && (
            <div className="grid gap-4 sm:grid-cols-3">
              {THEMES.map(([id, label, preview]) => (
                <button key={id} type="button" aria-pressed={theme === id} onClick={() => setTheme(id)} className={`bg-card rounded-2xl border-2 p-3 text-left ${theme === id ? 'border-primary' : 'border-transparent'}`}>
                  <span className={`block h-24 rounded-lg border ${preview}`} />
                  <span className="mt-3 block text-sm font-medium">{label}</span>
                </button>
              ))}
            </div>
          )}
        </div>
      </div>
    </Page>
  );
}
