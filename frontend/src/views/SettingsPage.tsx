'use client';
import { useTheme } from 'next-themes';
import { useQuery } from '@tanstack/react-query';
import { Check, HardDrive, KeyRound, LogOut, Palette, Sparkles, UserRound } from 'lucide-react';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { crossFade } from '@/kit/customizer/cross-fade';
import { useCustomizer, useKitTheme } from '@/kit/customizer/customizer-provider';
import { nearestRadius } from '@/kit/customizer/presets';

import { api } from '../api/client';
import { DeleteAccount } from '../components/DeleteAccount';
import { OllamaSetup } from '../components/OllamaSetup';
import { Page, PANEL } from '../components/Page';
import { PlanSettings } from '../components/PlanSettings';
import { ProviderSettings } from '../components/ProviderSettings';
import { useBilling } from '../hooks/useBilling';
import { useProviderRegistry } from '../hooks/useProviders';
import { useHealth } from '../hooks/useHealth';
import { useUrlState } from '../hooks/useUrlState';
import { signOut } from '../sign-out';

const TABS = [['account', 'Account', UserRound], ['plan', 'Plan', Sparkles], ['providers', 'Model providers', KeyRound], ['local', 'Local models', HardDrive], ['appearance', 'Appearance', Palette]] as const;
const MODES = [['light', 'Light', 'bg-[#f3f5fa]'], ['dark', 'Dark', 'bg-[#080e1c]'], ['system', 'System', 'bg-[linear-gradient(105deg,#f3f5fa_50%,#080e1c_50%)]']] as const;

function Appearance() {
  const { theme, setTheme } = useTheme();
  const { presets } = useKitTheme();
  const active = useCustomizer((state) => (state.custom ? 'custom' : state.preset));
  const set = useCustomizer((state) => state.set);

  return (
    <div className="space-y-6">
      <section className={`${PANEL} p-5`}>
        <h2 className="font-semibold">Color theme</h2>
        <p className="text-muted-foreground text-sm">Sets the colors of the app and its charts.</p>
        <div className="mt-4 grid gap-3 min-[30rem]:grid-cols-2 lg:grid-cols-3">
          {presets.map((preset) => (
            <button key={preset.id} type="button" aria-pressed={active === preset.id}
              onClick={() => crossFade(() => set({ preset: preset.id, custom: null, radius: nearestRadius(preset.radius) }))}
              className="hover:bg-muted/60 aria-pressed:border-primary aria-pressed:ring-primary flex items-center gap-3 rounded-lg border p-3 text-left text-sm font-medium aria-pressed:ring-1">
              <span aria-hidden="true" className="size-6 shrink-0 rounded-full ring-1 ring-black/10 dark:ring-white/40" style={{ background: preset.swatches[0] }} />
              <span className="min-w-0 flex-1 truncate">{preset.name}</span>
              {active === preset.id && <Check className="text-primary size-4 shrink-0" />}
            </button>
          ))}
        </div>
      </section>
      <section className={`${PANEL} p-5`}>
        <h2 className="font-semibold">Mode</h2>
        <div className="mt-4 grid gap-3 sm:grid-cols-3">
          {MODES.map(([id, label, preview]) => (
            <button key={id} type="button" aria-pressed={theme === id} onClick={() => crossFade(() => setTheme(id))} className="aria-pressed:border-primary aria-pressed:ring-primary rounded-lg border p-2 text-left aria-pressed:ring-1">
              <span className={`block h-16 rounded-md border ${preview}`} />
              <span className="mt-2 block text-sm font-medium">{label}</span>
            </button>
          ))}
        </div>
      </section>
    </div>
  );
}

export function SettingsPage() {
  const health = useHealth();
  const me = useQuery({
    queryKey: ['me'],
    queryFn: async ({ signal }) => (await api.GET('/api/v1/auth/me', { signal })).data!,
  });

  const { params, set } = useUrlState();
  const tab = params.get('tab') ?? 'account';
  // A shared server can turn off models that run on addresses users choose.
  const registry = useProviderRegistry().data;
  const tabs = TABS.filter(([id]) => id !== 'local' || !registry || registry.providers.some((item) => item.id === 'ollama'));
  const sellsPlans = useBilling().data?.enabled;
  const email = me.data?.email;

  return (
    <Page title="Settings" description="Your account, model providers and appearance.">
      <div className="grid items-start gap-8 md:grid-cols-[14rem_1fr]">
        <nav aria-label="Settings sections" className="flex gap-1 overflow-x-auto md:flex-col">
          {tabs.filter(([id]) => id !== 'plan' || sellsPlans).map(([id, label, Icon]) => (
            <button key={id} type="button" aria-current={tab === id ? 'page' : undefined} onClick={() => set({ tab: id })}
              className={`flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium whitespace-nowrap ${tab === id ? 'bg-accent text-accent-foreground' : 'text-muted-foreground hover:bg-muted hover:text-foreground'}`}>
              <Icon className="size-4" />{label}
            </button>
          ))}
        </nav>
        <div className="min-w-0">
          {tab === 'account' && (
            <div className={`${PANEL} divide-y`}>
              <div className="flex items-center gap-4 p-6">
                <span className="bg-primary text-primary-foreground grid size-14 shrink-0 place-items-center rounded-full text-xl font-bold">{email?.[0].toUpperCase()}</span>
                <p className="min-w-0 font-semibold wrap-break-word">Signed in as {email ?? '…'}</p>
              </div>
              <div className="flex items-center justify-between gap-3 p-6 text-sm">
                <span>Server connection</span>
                <Badge role="status" variant={health.isError ? 'destructive' : 'secondary'}>{health.isPending ? 'Checking…' : health.isError ? 'Cannot reach the server.' : `API status: ${health.data.status}`}</Badge>
              </div>
              <div className="p-6"><Button variant="outline" size="lg" onClick={() => void signOut()}><LogOut />Sign out</Button></div>
              {me.data && !me.data.expires_at && <DeleteAccount email={me.data.email} />}
            </div>
          )}
          {tab === 'plan' && <PlanSettings />}
          {tab === 'providers' && <ProviderSettings />}
          {tab === 'local' && <OllamaSetup />}
          {tab === 'appearance' && <Appearance />}
        </div>
      </div>
    </Page>
  );
}
