'use client';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Pencil, Trash2 } from 'lucide-react';
import { type FormEvent, useRef, useState } from 'react';

import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';

import { api } from '../api/client';
import { errorMessage } from '../api/errors';
import { ErrorAlert, Page, PANEL } from '../components/Page';
import { useMetrics } from '../hooks/useMetrics';

const EMPTY = { id: '', name: '', expression: '' };

export function MetricsPage() {
  const queryClient = useQueryClient();
  const metrics = useMetrics();
  const [form, setForm] = useState(EMPTY);
  const nameInput = useRef<HTMLInputElement>(null);
  const refresh = () => queryClient.invalidateQueries({ queryKey: ['metrics'] });

  const save = useMutation({
    mutationFn: async ({ id, ...body }: typeof EMPTY) =>
      id ? api.PUT('/api/v1/metrics/{metric_id}', { params: { path: { metric_id: id } }, body }) : api.POST('/api/v1/metrics', { body }),
    onSuccess: () => { setForm(EMPTY); return refresh(); },
  });
  const remove = useMutation({
    mutationFn: (id: string) => api.DELETE('/api/v1/metrics/{metric_id}', { params: { path: { metric_id: id } } }),
    onSuccess: (_, id) => { if (form.id === id) setForm(EMPTY); return refresh(); },
  });

  return (
    <Page title="Metrics" description="Say once what a term means. Every question about a dataset with these columns uses your formula.">
      <div className="grid items-start gap-6 lg:grid-cols-[1fr_22rem]">
        <div className="space-y-4 max-lg:order-last">
      {metrics.isPending && <Skeleton role="status" aria-label="Loading metrics" className="h-32" />}
      {(metrics.isError || remove.isError) && <ErrorAlert message={errorMessage(metrics.error ?? remove.error)} />}
      {metrics.data?.length === 0 && <p className="text-muted-foreground text-sm">No metrics yet.</p>}
      {metrics.data && metrics.data.length > 0 && (
        <ul className={`${PANEL} divide-y`}>
          {metrics.data.map((metric) => (
            <li key={metric.id} className="flex items-center gap-2 px-5 py-3">
              <div className="min-w-0 flex-1">
                <h2 className="font-semibold wrap-break-word">{metric.name}</h2>
                <code className="text-muted-foreground text-sm wrap-break-word">{metric.expression}</code>
              </div>
              <Button variant="ghost" size="icon-sm" aria-label={`Edit ${metric.name}`} onClick={() => { setForm({ id: metric.id, name: metric.name, expression: metric.expression }); save.reset(); nameInput.current?.focus(); }}><Pencil /></Button>
              <Button variant="ghost" size="icon-sm" aria-label={`Delete ${metric.name}`} disabled={remove.isPending} onClick={() => remove.mutate(metric.id)}><Trash2 /></Button>
            </li>
          ))}
        </ul>
      )}
        </div>
      <form onSubmit={(event: FormEvent) => { event.preventDefault(); save.mutate(form); }} className={`${PANEL} space-y-4 p-5 lg:sticky lg:top-20`}>
        <h2 className="font-semibold">{form.id ? 'Change this metric' : 'New metric'}</h2>
        <div className="grid gap-3">
          <label className="text-sm font-medium">Name
            <Input ref={nameInput} className="mt-1" required maxLength={60} placeholder="revenue" value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} />
          </label>
          <label className="text-sm font-medium">Formula
            <Input className="mt-1 font-mono" required maxLength={250} placeholder="SUM(price × quantity)" value={form.expression} onChange={(event) => setForm({ ...form, expression: event.target.value })} />
          </label>
        </div>
        <p className="text-muted-foreground text-sm">Use column names and SQL functions such as SUM, AVG or COUNT. Put a name with spaces in double quotes, like &quot;unit price&quot;. Upper and lower case do not matter.</p>
        {save.isError && <ErrorAlert message={errorMessage(save.error)} />}
        <div className="flex gap-2">
          <Button type="submit" disabled={save.isPending}>{form.id ? 'Save changes' : 'Add metric'}</Button>
          {form.id && <Button type="button" variant="outline" onClick={() => { setForm(EMPTY); save.reset(); }}>Cancel</Button>}
        </div>
      </form>
      </div>
    </Page>
  );
}
