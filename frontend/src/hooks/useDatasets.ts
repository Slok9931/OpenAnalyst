import { keepPreviousData, useQuery } from '@tanstack/react-query';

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

export function useDatasetPreview(datasetId: string, limit: number, offset: number) {
  return useQuery({
    queryKey: ['datasets', datasetId, 'preview', limit, offset],
    queryFn: async ({ signal }) => {
      const params = { path: { dataset_id: datasetId }, query: { limit, offset } };
      return (await api.GET('/api/v1/datasets/{dataset_id}/preview', { params, signal })).data!;
    },
    // Keep the current page on screen while the next one loads.
    placeholderData: keepPreviousData,
  });
}

export function useDatasetProfile(datasetId: string) {
  return useQuery({
    queryKey: ['datasets', datasetId, 'profile'],
    queryFn: async ({ signal }) => {
      const params = { path: { dataset_id: datasetId } };
      return (await api.GET('/api/v1/datasets/{dataset_id}/profile', { params, signal })).data!;
    },
  });
}

export function useDatasetCharts(datasetId: string) {
  return useQuery({
    queryKey: ['datasets', datasetId, 'charts'],
    queryFn: async ({ signal }) => {
      const params = { path: { dataset_id: datasetId } };
      return (await api.GET('/api/v1/datasets/{dataset_id}/charts', { params, signal })).data!;
    },
  });
}
