'use client';
import { Banknote, Calendar, Hash, KeyRound, Shapes, TextInitial, ToggleLeft, Type } from 'lucide-react';

import { Skeleton } from '@/components/ui/skeleton';

import type { Schemas } from '../api/client';
import { errorMessage } from '../api/errors';
import { useDatasetProfile } from '../hooks/useDatasets';
import { format } from './chartOptions';
import { ErrorAlert } from './Page';

type Column = Schemas['ColumnProfile'];
const TYPES = {
  id: ['Identifier', KeyRound], boolean: ['Yes or no', ToggleLeft], datetime: ['Date', Calendar], category: ['Category', Shapes],
  numeric: ['Number', Hash], currency: ['Money', Banknote], text: ['Text', TextInitial], other: ['Other', Type],
} as const;

/** What is in a column, in a few words. */
function describe({ semantic_type, min, max, distinct_count }: Column): string {
  if (typeof min === 'number' && typeof max === 'number' && semantic_type !== 'id') return `${format(min)} to ${format(max)}`;
  if (semantic_type === 'datetime' && min && max) return `${String(min).slice(0, 7)} to ${String(max).slice(0, 7)}`;
  return `${(distinct_count ?? 0).toLocaleString()} ${distinct_count === 1 ? 'value' : 'values'}`;
}

/** The columns of a dataset. Pressing one puts its name in the question. */
export function ColumnList({ datasetId, onPick }: { datasetId: string; onPick: (name: string) => void }) {
  const profile = useDatasetProfile(datasetId);
  if (profile.isPending) return <Skeleton role="status" aria-label="Loading columns" className="h-64" />;
  if (profile.isError) return <ErrorAlert message={errorMessage(profile.error)} />;
  return (
    <ul>
      {profile.data.columns.map((column) => {
        const [label, Icon] = TYPES[column.semantic_type];
        return (
          <li key={column.name}>
            <button type="button" className="hover:bg-muted focus-visible:ring-ring/50 flex w-full items-start gap-2.5 rounded-lg px-2 py-1.5 text-left outline-none focus-visible:ring-3" title={`${label}. Press to add it to your question`} onClick={() => onPick(column.name)}>
              <Icon aria-label={label} className="text-muted-foreground mt-0.5 size-4 shrink-0" />
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm font-medium">{column.name}</span>
                <span className="text-muted-foreground block truncate text-xs tabular-nums">{describe(column)}{column.null_count > 0 && `, ${format(column.null_pct)}% missing`}</span>
              </span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}
