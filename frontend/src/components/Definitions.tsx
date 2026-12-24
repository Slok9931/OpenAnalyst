'use client';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';

import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';
import { Link } from '@/src/router';

import { api } from '../api/client';
import { errorMessage } from '../api/errors';
import { useMetrics } from '../hooks/useMetrics';
import { ErrorAlert, PANEL } from './Page';

/** What the model is told about the meaning of this dataset. */
export default function Definitions({ datasetId }: { datasetId: string }) {
  const queryClient = useQueryClient();
  const params = { path: { dataset_id: datasetId } };
  const queryKey = ['datasets', datasetId, 'columns'];
  const metrics = useMetrics(datasetId);
  const columns = useQuery({
    queryKey,
    queryFn: async ({ signal }) => (await api.GET('/api/v1/datasets/{dataset_id}/columns', { params, signal })).data!,
  });
  // Descriptions that were edited but not saved.
  const [edits, setEdits] = useState<Record<string, string>>({});
  const save = useMutation({
    mutationFn: async () => (await api.PATCH('/api/v1/datasets/{dataset_id}/columns', { params, body: { descriptions: edits } })).data!,
    onSuccess: (data) => { setEdits({}); queryClient.setQueryData(queryKey, data); },
  });

  if (columns.isPending) return <Skeleton role="status" aria-label="Loading definitions" className="h-64" />;
  if (columns.isError) return <ErrorAlert message={errorMessage(columns.error)} />;

  return (
    <div className="space-y-6">
      <section className={PANEL}>
        <header className="border-b p-5">
          <h2 className="text-base font-semibold">Metrics</h2>
          <p className="text-muted-foreground text-sm">Shared by all your datasets. <Link to="/metrics" className="text-primary underline underline-offset-4">Add or change metrics</Link></p>
        </header>
        {metrics.isError && <div className="p-5"><ErrorAlert message={errorMessage(metrics.error)} /></div>}
        {metrics.data?.length === 0 && <p className="text-muted-foreground p-5 text-sm">No metrics yet.</p>}
        <ul className="divide-y">
          {metrics.data?.map((metric) => (
            <li key={metric.id} className="space-y-0.5 px-5 py-3 text-sm">
              <p><span className="font-medium">{metric.name}</span> <code className="text-muted-foreground wrap-break-word">{metric.expression}</code></p>
              <p className="text-muted-foreground wrap-break-word">{metric.problem ? `Not used here. ${metric.problem}` : 'Used for questions about this dataset'}</p>
            </li>
          ))}
        </ul>
      </section>
      <form className={PANEL} onSubmit={(event) => { event.preventDefault(); save.mutate(); }}>
        <header className="flex flex-wrap items-center justify-between gap-3 border-b p-5">
          <div>
            <h2 className="text-base font-semibold">Columns</h2>
            <p className="text-muted-foreground text-sm">Explain names or codes a model could misread, such as “amt is in cents”.</p>
          </div>
          <Button type="submit" disabled={Object.keys(edits).length === 0 || save.isPending}>Save descriptions</Button>
        </header>
        {save.isError && <div className="p-5 pb-0"><ErrorAlert message={errorMessage(save.error)} /></div>}
        <ul className="divide-y">
          {columns.data.columns?.map((column) => (
            <li key={column.name} className="grid items-center gap-2 px-5 py-3 sm:grid-cols-[16rem_1fr]">
              <p className="min-w-0 text-sm"><span className="font-medium wrap-break-word">{column.name}</span> <span className="text-muted-foreground">{column.dtype}</span></p>
              <Input aria-label={`Description of ${column.name}`} maxLength={1000} placeholder="No description" value={edits[column.name] ?? column.description ?? ''} onChange={(event) => setEdits({ ...edits, [column.name]: event.target.value })} />
            </li>
          ))}
        </ul>
      </form>
    </div>
  );
}
