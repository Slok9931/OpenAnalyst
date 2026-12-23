'use client';
import { Columns3, FileSpreadsheet, Rows3, Search } from 'lucide-react';
import { useState } from 'react';
import { Link } from '@/src/router';

import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';

import { errorMessage } from '../api/errors';
import { ErrorAlert, Page } from '../components/Page';
import { UploadDropzone } from '../components/UploadDropzone';
import { useDatasets } from '../hooks/useDatasets';

export function DatasetsPage() {
  const datasets = useDatasets();
  const [query, setQuery] = useState('');
  const items = datasets.data?.items ?? [];
  const matches = items.filter((d) =>
    `${d.name} ${d.original_filename}`.toLowerCase().includes(query.trim().toLowerCase()),
  );

  return (
    <Page title="Datasets" description="Upload a file, then open it to explore.">
      <UploadDropzone />
      {items.length > 0 && (
        <dl className="grid gap-4 sm:grid-cols-3">
          {[
            ['Datasets', datasets.data!.total],
            ['Rows listed', items.reduce((sum, d) => sum + d.row_count, 0)],
            ['Columns listed', items.reduce((sum, d) => sum + d.column_count, 0)],
          ].map(([label, value]) => (
            <div key={label} className="bg-card rounded-xl border p-5">
              <dt className="text-muted-foreground text-sm">{label}</dt>
              <dd className="text-3xl font-bold">{value.toLocaleString()}</dd>
            </div>
          ))}
        </dl>
      )}
      {datasets.isPending && (
        <div role="status" aria-label="Loading datasets">
          <Skeleton className="h-24 w-full" />
        </div>
      )}
      {datasets.isError && <ErrorAlert message={errorMessage(datasets.error)} />}
      {datasets.data?.total === 0 && (
        <p className="text-muted-foreground text-center text-sm">No datasets yet.</p>
      )}
      {items.length > 0 && (
        <div className="space-y-4">
          <div className="relative">
            <Search className="text-muted-foreground absolute top-1/2 left-3 size-4 -translate-y-1/2" />
            <Input
              type="search"
              aria-label="Search datasets"
              placeholder="Search by name or file"
              className="bg-card h-11 max-w-sm pl-9"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
          </div>
          <ul className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
            {matches.map((dataset) => (
              <li key={dataset.id} className="bg-card hover:border-primary relative flex flex-wrap items-center gap-x-4 gap-y-3 rounded-2xl border p-5">
                <FileSpreadsheet className="text-primary size-5 shrink-0" />
                <div className="min-w-0 flex-1 basis-48">
                  <Link to={`/datasets/${dataset.id}`} className="block truncate font-medium after:absolute after:inset-0">
                    {dataset.name}
                  </Link>
                  <p className="text-muted-foreground truncate text-sm">{dataset.original_filename}</p>
                </div>
                <p className="text-muted-foreground flex items-center gap-1.5 text-sm">
                  <Rows3 className="size-4" />
                  {dataset.row_count.toLocaleString()} rows
                </p>
                <p className="text-muted-foreground flex items-center gap-1.5 text-sm">
                  <Columns3 className="size-4" />
                  {dataset.column_count} columns
                </p>
              </li>
            ))}
          </ul>
          {matches.length === 0 && <p className="p-4 text-sm">No datasets match your search.</p>}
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
