import { FileSpreadsheet } from 'lucide-react';
import { Link } from 'react-router';

import { Card, CardContent, CardHeader } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';

import { errorMessage } from '../api/errors';
import { ErrorAlert, Page } from '../components/Page';
import { UploadDropzone } from '../components/UploadDropzone';
import { useDatasets } from '../hooks/useDatasets';

export function DatasetsPage() {
  const datasets = useDatasets();

  return (
    <Page title="Datasets" description="Upload a file, then open it to explore.">
      <UploadDropzone />
      {datasets.isPending && (
        <div role="status" aria-label="Loading datasets">
          <Skeleton className="h-24 w-full" />
        </div>
      )}
      {datasets.isError && <ErrorAlert message={errorMessage(datasets.error)} />}
      {datasets.data?.total === 0 && (
        <p className="text-muted-foreground text-center text-sm">No datasets yet.</p>
      )}
      <ul className="grid gap-4 sm:grid-cols-2">
        {datasets.data?.items.map((dataset) => (
          <li key={dataset.id} className="min-w-0">
            <Card className="hover:bg-accent/50 relative h-full gap-2">
              <CardHeader className="flex items-center gap-2">
                <FileSpreadsheet className="text-muted-foreground size-5 shrink-0" />
                <Link
                  to={`/datasets/${dataset.id}`}
                  className="truncate font-medium after:absolute after:inset-0"
                >
                  {dataset.name}
                </Link>
              </CardHeader>
              <CardContent className="text-muted-foreground text-sm wrap-break-word">
                <p>{dataset.original_filename}</p>
                <p>
                  {dataset.row_count.toLocaleString()} rows · {dataset.column_count} columns
                </p>
              </CardContent>
            </Card>
          </li>
        ))}
      </ul>
      {datasets.data && datasets.data.total > datasets.data.items.length && (
        <p className="text-muted-foreground text-sm">
          Showing {datasets.data.items.length} of {datasets.data.total}.
        </p>
      )}
    </Page>
  );
}
