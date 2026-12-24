import { useQuery } from '@tanstack/react-query';

import { api } from '../api/client';

/** The newest conversations, of one dataset or of all. */
export function useConversations(datasetId?: string, limit = 50) {
  return useQuery({
    queryKey: ['conversations', datasetId ?? '', limit],
    queryFn: async ({ signal }) =>
      (await api.GET('/api/v1/conversations', { params: { query: { dataset_id: datasetId, limit } }, signal })).data!.items,
  });
}
