import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, type Schemas } from '../api/client';

export type Dashboard = Schemas['DashboardResponse'];
export type DashboardItem = Schemas['DashboardItemResponse'];

export function useDashboards(enabled = true) {
  return useQuery({
    queryKey: ['dashboards'],
    enabled,
    queryFn: async ({ signal }) => (await api.GET('/api/v1/dashboards', { signal })).data!.items,
  });
}

export function useDashboard(id: string) {
  return useQuery({
    queryKey: ['dashboards', id],
    queryFn: async ({ signal }) =>
      (await api.GET('/api/v1/dashboards/{dashboard_id}', { params: { path: { dashboard_id: id } }, signal })).data!,
  });
}

export function useCreateDashboard() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (name: string) => (await api.POST('/api/v1/dashboards', { body: { name } })).data!,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['dashboards'] }),
  });
}

/** Run a change that answers with the whole dashboard, and show that answer. */
export function useDashboardChange<T>(id: string, change: (input: T) => Promise<Dashboard>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: change,
    onSuccess: (data) => {
      queryClient.setQueryData(['dashboards', id], data);
      void queryClient.invalidateQueries({ queryKey: ['dashboards'], exact: true });
    },
    // Drop an optimistic change that was not saved.
    onError: () => queryClient.invalidateQueries({ queryKey: ['dashboards', id] }),
  });
}
