import { useQuery } from '@tanstack/react-query';

import { api } from '../api/client';

export function useHealth() {
  return useQuery({
    queryKey: ['health'],
    queryFn: async ({ signal }) => (await api.GET('/api/v1/health', { signal })).data!,
  });
}
