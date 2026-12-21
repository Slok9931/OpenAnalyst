import { useQuery } from '@tanstack/react-query';
import { LogOut } from 'lucide-react';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  Card,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';

import { api } from '../api/client';
import { Page } from '../components/Page';
import { ProviderSettings } from '../components/ProviderSettings';
import { useHealth } from '../hooks/useHealth';
import { useAuthStore } from '../store/authStore';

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

  return (
    <Page title="Settings">
      <Card>
        <CardHeader>
          <CardTitle>Account</CardTitle>
          <CardDescription>Signed in as {me.data?.email ?? '…'}</CardDescription>
        </CardHeader>
        <CardFooter className="flex-wrap justify-between gap-2">
          <Button variant="outline" onClick={signOut}>
            <LogOut />
            Sign out
          </Button>
          <Badge role="status" variant={health.isError ? 'destructive' : 'secondary'}>
            {health.isPending && 'Checking the API…'}
            {health.isError && 'Cannot reach the API.'}
            {health.isSuccess && `API status: ${health.data.status}`}
          </Badge>
        </CardFooter>
      </Card>
      <ProviderSettings />
    </Page>
  );
}
