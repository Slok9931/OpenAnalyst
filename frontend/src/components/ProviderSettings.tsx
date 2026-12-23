'use client';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';

import { api, type Schemas } from '../api/client';
import { errorMessage } from '../api/errors';
import { useConnectionTest, useProviderRegistry } from '../hooks/useProviders';
import { useProviderStore } from '../store/providerStore';
import { ErrorAlert } from './Page';
import { ProviderForm } from './ProviderForm';
import { TestStatus } from './TestStatus';

interface Saved {
  id: string;
  name: string;
  detail: string;
  selection: Schemas['ProviderSelection'];
}

function SavedRow({ item, onRemove }: { item: Saved; onRemove: () => void }) {
  const test = useConnectionTest();

  return (
    <li className="space-y-2 rounded-lg border p-3">
      <div className="flex flex-wrap items-center gap-2">
        <div className="min-w-0 flex-1">
          <p className="truncate font-medium">{item.name}</p>
          <p className="text-muted-foreground text-sm wrap-break-word">{item.detail}</p>
        </div>
        <Button
          variant="outline"
          size="sm"
          aria-label={`Test ${item.name}`}
          disabled={test.isPending}
          onClick={() => test.mutate(item.selection)}
        >
          Test
        </Button>
        <Button variant="ghost" size="sm" aria-label={`Remove ${item.name}`} onClick={onRemove}>
          Remove
        </Button>
      </div>
      <TestStatus test={test} />
    </li>
  );
}

function SavedList({ onServer }: { onServer: boolean }) {
  const queryClient = useQueryClient();
  const { items: local, remove: removeLocal } = useProviderStore();
  const server = useQuery({
    queryKey: ['provider-configs'],
    enabled: onServer,
    queryFn: async ({ signal }) =>
      (await api.GET('/api/v1/providers/configs', { signal })).data!,
  });
  const removeServer = useMutation({
    mutationFn: async (id: string) => {
      const params = { path: { config_id: id } };
      await api.DELETE('/api/v1/providers/configs/{config_id}', { params });
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['provider-configs'] }),
  });

  const saved: Saved[] = onServer
    ? (server.data?.items ?? []).map((item) => ({
        id: item.id,
        name: item.name,
        detail: `${item.provider} · ${item.model} · ${item.has_api_key ? 'key saved' : 'no key'}`,
        selection: { config_id: item.id },
      }))
    : local.map((item) => ({
        id: item.id,
        name: item.name,
        detail: `${item.provider} · ${item.model} · ${item.apiKey ? 'key saved' : 'no key'}`,
        selection: {
          provider: item.provider,
          model: item.model,
          api_key: item.apiKey,
          api_base: item.baseUrl,
        },
      }));
  const error = server.error ?? removeServer.error;

  return (
    <div className="space-y-2">
      <h2 className="border-t pt-5 font-semibold">Saved providers</h2>
      {error && <ErrorAlert message={errorMessage(error)} />}
      {saved.length === 0 && !(onServer && server.isPending) && (
        <p className="text-muted-foreground text-sm">No providers saved yet.</p>
      )}
      <ul className="space-y-2">
        {saved.map((item) => (
          <SavedRow
            key={item.id}
            item={item}
            onRemove={() => (onServer ? removeServer.mutate(item.id) : removeLocal(item.id))}
          />
        ))}
      </ul>
    </div>
  );
}

export function ProviderSettings() {
  const registry = useProviderRegistry();
  const onServer = registry.data?.key_storage_mode === 'server';

  return (
    <Card className="shadow-(--surface-shadow)">
      <CardHeader>
        <CardTitle className="font-semibold">Model providers</CardTitle>
        {registry.data && (
          <CardDescription>
            {onServer
              ? 'Your key is stored encrypted on the OpenAnalyst server and is never shown again.'
              : 'Your key is stored unencrypted in this browser and removed when you sign out. It is sent to the OpenAnalyst server only to make your requests, and is not saved there.'}
          </CardDescription>
        )}
      </CardHeader>
      <CardContent className="space-y-6">
        {registry.isPending && <Skeleton className="h-40" />}
        {registry.isError && <ErrorAlert message={errorMessage(registry.error)} />}
        {registry.data && (
          <>
            <ProviderForm registry={registry.data} />
            <SavedList onServer={onServer} />
          </>
        )}
      </CardContent>
    </Card>
  );
}
