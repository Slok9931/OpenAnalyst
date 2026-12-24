import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, type Schemas } from '../api/client';
import { useProviderStore } from '../store/providerStore';

export function useProviderRegistry() {
  return useQuery({
    queryKey: ['providers'],
    queryFn: async ({ signal }) => (await api.GET('/api/v1/providers', { signal })).data!,
  });
}

export function useModels(provider: string) {
  return useQuery({
    queryKey: ['models', provider],
    enabled: provider !== '',
    queryFn: async ({ signal }) => {
      const params = { query: { provider } };
      return (await api.GET('/api/v1/models', { params, signal })).data!;
    },
  });
}

export function useConnectionTest() {
  return useMutation({
    // The request can hold an API key, so it is not kept in the cache afterwards.
    gcTime: 0,
    mutationFn: async (body: Schemas['ProviderSelection']) =>
      (await api.POST('/api/v1/providers/test', { body })).data!,
  });
}

export interface NewProvider {
  name: string;
  provider: string;
  model: string;
  apiKey: string | null;
  baseUrl: string | null;
}

/** Save a provider where the server says keys belong: on the server or in this browser. */
export function useSaveProvider(onSuccess?: () => void) {
  const queryClient = useQueryClient();
  const onServer = useProviderRegistry().data?.key_storage_mode === 'server';
  const addLocal = useProviderStore((state) => state.add);
  return useMutation({
    gcTime: 0,
    mutationFn: async ({ apiKey, baseUrl, ...rest }: NewProvider) => {
      if (!onServer) return addLocal({ ...rest, apiKey, baseUrl });
      await api.POST('/api/v1/providers/configs', { body: { ...rest, api_key: apiKey, base_url: baseUrl } });
      await queryClient.invalidateQueries({ queryKey: ['provider-configs'] });
    },
    onSuccess,
  });
}

/** The models the user saved, on the server or in this browser, and how a request names one. */
export function useSavedProviders() {
  const onServer = useProviderRegistry().data?.key_storage_mode === 'server';
  const local = useProviderStore((state) => state.items);
  const saved = useQuery({
    queryKey: ['provider-configs'],
    enabled: onServer,
    queryFn: async ({ signal }) => (await api.GET('/api/v1/providers/configs', { signal })).data!,
  });
  const providers: { id: string; name: string; model: string }[] = onServer ? (saved.data?.items ?? []) : local;

  function select(id: string): Schemas['ProviderSelection'] {
    if (onServer) return { config_id: id };
    const item = local.find((p) => p.id === id);
    return { provider: item?.provider, model: item?.model, api_key: item?.apiKey, api_base: item?.baseUrl };
  }
  return { providers, select };
}
