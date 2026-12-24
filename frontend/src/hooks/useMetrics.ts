import { useQuery } from '@tanstack/react-query';

import { api } from '../api/client';

/** All metrics, or with a dataset, also why it cannot use some of them. */
export function useMetrics(datasetId?: string) {
  return useQuery({
    queryKey: ['metrics', datasetId ?? ''],
    queryFn: async ({ signal }) =>
      (await api.GET('/api/v1/metrics', { params: { query: { dataset_id: datasetId } }, signal })).data!.items,
  });
}
