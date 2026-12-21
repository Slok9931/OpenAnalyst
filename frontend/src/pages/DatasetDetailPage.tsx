import { ArrowLeft } from 'lucide-react';
import { Link, useParams } from 'react-router';

import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';

import { errorMessage } from '../api/errors';
import { DataTable } from '../components/DataTable';
import { ErrorAlert, Page } from '../components/Page';
import { useDataset } from '../hooks/useDatasets';

export function DatasetDetailPage() {
  const { datasetId = '' } = useParams();
  const dataset = useDataset(datasetId);

  if (dataset.isPending) return <Skeleton role="status" aria-label="Loading" className="h-32" />;
  if (dataset.isError) return <ErrorAlert message={errorMessage(dataset.error)} />;

  const stats = [
    { label: 'Rows', value: dataset.data.row_count.toLocaleString() },
    { label: 'Columns', value: dataset.data.column_count.toLocaleString() },
  ];

  return (
    <Page title={dataset.data.name} description={dataset.data.original_filename}>
      <Button variant="outline" size="sm" asChild>
        <Link to="/datasets">
          <ArrowLeft />
          All datasets
        </Link>
      </Button>
      <dl className="grid grid-cols-2 gap-4">
        {stats.map(({ label, value }) => (
          <Card key={label} className="gap-1 px-6">
            <dt className="text-muted-foreground text-sm">{label}</dt>
            <dd className="text-3xl font-semibold">{value}</dd>
          </Card>
        ))}
      </dl>
      <DataTable key={datasetId} datasetId={datasetId} />
      <p className="text-muted-foreground text-sm">Profile charts are coming soon.</p>
    </Page>
  );
}
