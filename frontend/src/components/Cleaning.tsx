'use client';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { RotateCcw, Sparkles, Undo2 } from 'lucide-react';
import { useState } from 'react';

import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';

import { api, type Schemas } from '../api/client';
import { errorMessage } from '../api/errors';
import { ErrorAlert, PANEL } from './Page';

type Suggestion = Schemas['CleaningSuggestion'];

export default function Cleaning({ datasetId }: { datasetId: string }) {
  const queryClient = useQueryClient();
  const queryKey = ['datasets', datasetId, 'cleaning'];
  const path = { dataset_id: datasetId };
  // Choices that differ from the recommendation, by title.
  const [choices, setChoices] = useState<Record<string, boolean>>({});

  const cleaning = useQuery({
    queryKey,
    queryFn: async ({ signal }) =>
      (await api.GET('/api/v1/datasets/{dataset_id}/cleaning', { params: { path }, signal })).data!,
  });
  const change = useMutation({
    mutationFn: async (action: { apply: Suggestion[] } | { undo: string } | 'restore') => {
      if (action === 'restore') return (await api.DELETE('/api/v1/datasets/{dataset_id}/cleaning', { params: { path } })).data!;
      if ('undo' in action) return (await api.DELETE('/api/v1/datasets/{dataset_id}/cleaning/{entry_id}', { params: { path: { ...path, entry_id: action.undo } } })).data!;
      return (await api.POST('/api/v1/datasets/{dataset_id}/cleaning', { params: { path }, body: { steps: action.apply.map((item) => item.step) } })).data!;
    },
    onSuccess: async (data) => {
      setChoices({});
      // The preview, profile, charts and insights all describe the old data.
      await queryClient.invalidateQueries({ queryKey: ['datasets'] });
      queryClient.setQueryData(queryKey, data);
    },
  });

  if (cleaning.isPending) return <Skeleton role="status" aria-label="Looking for problems" className="h-64" />;
  if (cleaning.isError) return <ErrorAlert message={errorMessage(cleaning.error)} />;

  const { suggestions, log } = cleaning.data;
  const isChosen = (item: Suggestion) => choices[item.title] ?? item.recommended;
  const chosen = suggestions.filter(isChosen);

  return (
    <div className="space-y-6">
      {change.isError && <ErrorAlert message={errorMessage(change.error)} />}
      <section className={PANEL}>
        <header className="flex flex-wrap items-center justify-between gap-3 border-b p-5">
          <div>
            <h2 className="text-base font-semibold">Suggested fixes</h2>
            <p className="text-muted-foreground text-sm">Nothing changes until you apply it. Your original file is always kept.</p>
          </div>
          {suggestions.length > 0 && (
            <Button disabled={chosen.length === 0 || change.isPending} onClick={() => change.mutate({ apply: chosen })}>
              <Sparkles /> {change.isPending ? 'Working…' : `Apply ${chosen.length} ${chosen.length === 1 ? 'fix' : 'fixes'}`}
            </Button>
          )}
        </header>
        {suggestions.length === 0 && <p className="text-muted-foreground p-5 text-sm">No problems found.</p>}
        <ul className="divide-y">
          {suggestions.map((item) => (
            <li key={item.title}>
              <label className="hover:bg-muted/40 flex cursor-pointer items-start gap-3 px-5 py-3.5">
                <input type="checkbox" className="accent-primary mt-1 size-4 shrink-0" checked={isChosen(item)} disabled={change.isPending} onChange={(event) => setChoices({ ...choices, [item.title]: event.target.checked })} />
                <span className="min-w-0 flex-1">
                  <span className="block font-medium wrap-break-word">{item.title}</span>
                  <span className="text-muted-foreground block text-sm">{item.detail}</span>
                </span>
                <span className="text-muted-foreground shrink-0 text-sm tabular-nums">{item.affected.toLocaleString()} {item.affected === 1 ? 'value' : 'values'}</span>
              </label>
            </li>
          ))}
        </ul>
      </section>

      {log.length > 0 && (
        <section className={PANEL}>
          <header className="flex flex-wrap items-center justify-between gap-3 border-b p-5">
            <div>
              <h2 className="text-base font-semibold">Applied fixes</h2>
              <p className="text-muted-foreground text-sm">Undo one, and the others are applied again without it.</p>
            </div>
            <Button variant="outline" disabled={change.isPending} onClick={() => change.mutate('restore')}><RotateCcw /> Restore original</Button>
          </header>
          <ol className="divide-y">
            {log.map((entry) => (
              <li key={entry.id} className="flex items-center gap-3 px-5 py-3">
                <div className="min-w-0 flex-1">
                  <p className="font-medium wrap-break-word">{entry.title}</p>
                  <p className="text-muted-foreground text-sm">{entry.affected.toLocaleString()} affected, {new Date(entry.applied_at).toLocaleString()}</p>
                </div>
                <Button variant="ghost" size="sm" aria-label={`Undo: ${entry.title}`} disabled={change.isPending} onClick={() => change.mutate({ undo: entry.id })}><Undo2 /> Undo</Button>
              </li>
            ))}
          </ol>
        </section>
      )}
    </div>
  );
}
