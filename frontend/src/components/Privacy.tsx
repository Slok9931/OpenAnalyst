'use client';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { Checkbox } from '@/components/ui/checkbox';
import { Skeleton } from '@/components/ui/skeleton';
import { Switch } from '@/components/ui/switch';

import { api } from '../api/client';
import { errorMessage } from '../api/errors';
import { ErrorAlert, PANEL } from './Page';

const KINDS = { PERSON: 'Looks like names', EMAIL: 'Looks like emails', PHONE: 'Looks like phone numbers', VALUE: 'Looks personal' };

export default function Privacy({ datasetId }: { datasetId: string }) {
  const queryClient = useQueryClient();
  const queryKey = ['datasets', datasetId, 'privacy'];
  const params = { path: { dataset_id: datasetId } };
  const privacy = useQuery({
    queryKey,
    queryFn: async ({ signal }) => (await api.GET('/api/v1/datasets/{dataset_id}/privacy', { params, signal })).data!,
  });
  const save = useMutation({
    mutationFn: async (body: { enabled: boolean; columns: string[] }) =>
      (await api.PUT('/api/v1/datasets/{dataset_id}/privacy', { params, body })).data!,
    onSuccess: (data) => {
      queryClient.setQueryData(queryKey, data);
      void queryClient.invalidateQueries({ queryKey: ['datasets'], predicate: (query) => !query.queryKey.includes('privacy') });
    },
  });

  if (privacy.isPending) return <Skeleton role="status" aria-label="Loading privacy settings" className="h-64" />;
  if (privacy.isError) return <ErrorAlert message={errorMessage(privacy.error)} />;

  const { enabled, columns } = privacy.data;
  const masked = columns.filter((column) => column.masked).map((column) => column.name);

  return (
    <div className="space-y-6">
      {save.isError && <ErrorAlert message={errorMessage(save.error)} />}
      <section className={`${PANEL} space-y-3 p-5`}>
        <label className="flex items-center gap-3 font-semibold">
          <Switch checked={enabled} disabled={save.isPending} onCheckedChange={(on) => save.mutate({ enabled: on, columns: masked })} />
          Hide personal data from models
        </label>
        <p className="text-muted-foreground max-w-3xl text-sm">
          Real values are replaced with stand-ins such as PERSON_1 before anything is sent to a model, and put back in the answer on this server. You still see your real data.
          Emails and phone numbers are hidden wherever they appear, and so is every value of the columns you pick.
        </p>
        <p className="text-muted-foreground max-w-3xl text-sm">
          Not covered: names inside longer text in columns you did not pick, first names typed in lower case in a question, and column names or descriptions. For full privacy, use a local model.
        </p>
      </section>
      {enabled && (
        <section className={PANEL}>
          <h2 className="text-base border-b p-5 font-semibold">Hidden columns</h2>
          <ul className="divide-y">
            {columns.map((column) => (
              <li key={column.name}>
                <label className="flex items-center gap-3 px-5 py-3">
                  <Checkbox checked={column.masked} disabled={save.isPending}
                    onCheckedChange={(on) => save.mutate({ enabled, columns: on ? [...masked, column.name] : masked.filter((name) => name !== column.name) })} />
                  <span className="min-w-0 font-medium wrap-break-word">{column.name}</span>
                  {column.suggested && <span className="text-muted-foreground text-sm">{KINDS[column.suggested]}</span>}
                </label>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
