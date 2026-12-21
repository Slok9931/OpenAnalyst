import { useMutation, useQuery } from '@tanstack/react-query';

import { api, type Schemas } from '../api/client';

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
