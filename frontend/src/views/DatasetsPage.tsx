'use client';
import { Dropdown } from '@/components/dropdown';
import { ChevronRight, FileSpreadsheet, Search, ShieldCheck } from 'lucide-react';
import { useState } from 'react';
import { Link } from '@/src/router';

import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';

import { errorMessage } from '../api/errors';
import { ago } from '../components/ago';
import { ConnectSource } from '../components/ConnectSource';
import { ErrorAlert, Page, PANEL } from '../components/Page';
import { UploadDropzone } from '../components/UploadDropzone';
import { useDatasets } from '../hooks/useDatasets';

const SORTS = [
  { value: 'recent', label: 'Newest first' },
  { value: 'name', label: 'Name, A to Z' },
  { value: 'rows', label: 'Most rows' },
];
const COLUMNS = 'sm:grid-cols-[auto_minmax(0,1fr)_6rem_5rem_7rem_auto]';

export function DatasetsPage() {
  const datasets = useDatasets();
  const [query, setQuery] = useState('');
  const [sort, setSort] = useState('recent');
  const items = datasets.data?.items ?? [];
  const matches = items.filter((d) =>
    `${d.name} ${d.original_filename}`.toLowerCase().includes(query.trim().toLowerCase()),
  );
  if (sort === 'name') matches.sort((a, b) => a.name.localeCompare(b.name));
  if (sort === 'rows') matches.sort((a, b) => b.row_count - a.row_count);

  return (
    <Page title="Datasets" description="Open one to ask questions, explore and clean it.">
      <div className={items.length > 0 ? 'grid items-start gap-3 lg:grid-cols-[1fr_auto]' : 'space-y-4'}>
        <UploadDropzone />
        <ConnectSource />
      </div>
      {datasets.isPending && (
        <div role="status" aria-label="Loading datasets">
          <Skeleton className="h-40 w-full" />
        </div>
      )}
      {datasets.isError && <ErrorAlert message={errorMessage(datasets.error)} />}
      {datasets.data?.total === 0 && (
        <p className="text-muted-foreground text-center text-sm">No datasets yet. Upload a file above to start.</p>
      )}
      {items.length > 0 && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative w-full sm:max-w-xs">
              <Search className="text-muted-foreground absolute top-1/2 left-3 size-4 -translate-y-1/2" />
              <Input
                type="search"
                aria-label="Search datasets"
                placeholder="Search by name or file"
                className="bg-card pl-9"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
              />
            </div>
            <Dropdown label="Sort datasets" className="w-44" value={sort} options={SORTS} onChange={setSort} />
            <p className="text-muted-foreground ms-auto text-sm" aria-live="polite">
              {matches.length} of {datasets.data!.total} {datasets.data!.total === 1 ? 'dataset' : 'datasets'}
            </p>
          </div>
          <div className={`${PANEL} overflow-hidden`}>
            <div aria-hidden="true" className={`text-muted-foreground bg-muted hidden gap-4 px-4 py-2.5 text-sm font-medium sm:grid ${COLUMNS}`}>
              <span className="w-9" />
              <span>Name</span>
              <span className="text-right">Rows</span>
              <span className="text-right">Columns</span>
              <span className="text-right">Added</span>
              <span className="w-4" />
            </div>
            <ul className="divide-y">
              {matches.map((dataset) => (
                <li key={dataset.id} className={`hover:bg-accent/50 relative grid grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-x-4 px-4 py-3 ${COLUMNS}`}>
                  <span className="bg-accent text-accent-foreground grid size-9 place-items-center rounded-lg">
                    <FileSpreadsheet className="size-4" />
                  </span>
                  <div className="min-w-0">
                    <Link to={`/datasets/${dataset.id}`} className="block truncate font-semibold after:absolute after:inset-0">
                      {dataset.name}
                    </Link>
                    <p className="text-muted-foreground flex items-center gap-1.5 text-sm">
                      <span className="truncate">{dataset.original_filename}</span>
                      {dataset.masks_personal_data && <ShieldCheck aria-label="Personal data is hidden from models" className="size-4 shrink-0" />}
                    </p>
                    <p className="text-muted-foreground text-xs sm:hidden">
                      {dataset.row_count.toLocaleString()} rows, {dataset.column_count} columns
                    </p>
                  </div>
                  <span className="hidden text-right text-sm tabular-nums sm:block">{dataset.row_count.toLocaleString()}</span>
                  <span className="hidden text-right text-sm tabular-nums sm:block">{dataset.column_count}</span>
                  <span className="text-muted-foreground hidden text-right text-sm sm:block">{ago(dataset.created_at)}</span>
                  <ChevronRight aria-hidden="true" className="text-muted-foreground size-4" />
                </li>
              ))}
            </ul>
            {matches.length === 0 && <p className="p-4 text-sm">No datasets match your search.</p>}
          </div>
        </div>
      )}
      {datasets.data && datasets.data.total > datasets.data.items.length && (
        <p className="text-muted-foreground text-sm">
          Showing {datasets.data.items.length} of {datasets.data.total}.
        </p>
      )}
    </Page>
  );
}
