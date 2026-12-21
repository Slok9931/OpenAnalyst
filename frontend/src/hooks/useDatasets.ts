import { useQuery } from '@tanstack/react-query';

import { api } from '../api/client';

export function useDatasets() {
  return useQuery({
    queryKey: ['datasets'],
    queryFn: async ({ signal }) =>
      (await api.GET('/api/v1/datasets', { params: { query: { limit: 200 } }, signal })).data!,
  });
}

export function useDataset(datasetId: string) {
  return useQuery({
    queryKey: ['datasets', datasetId],
    queryFn: async ({ signal }) => {
      const params = { path: { dataset_id: datasetId } };
      return (await api.GET('/api/v1/datasets/{dataset_id}', { params, signal })).data!;
    },
  });
}
