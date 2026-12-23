'use client';
import { ArrowLeft, ChartColumn, Columns3, Rows3, Table2 } from 'lucide-react';
import { lazy, Suspense } from 'react';
import { Link, useParams } from '@/src/router';

import { Button, buttonVariants } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';

import { errorMessage } from '../api/errors';
import { DataTable } from '../components/DataTable';
import { ErrorAlert, Page } from '../components/Page';
import { useDataset } from '../hooks/useDatasets';

// Loaded on demand, because ECharts is large.
const ProfileView = lazy(() => import('../components/ProfileView'));

export function DatasetDetailPage() {
  const { datasetId = '' } = useParams();
  const dataset = useDataset(datasetId);

  if (dataset.isPending) return <Skeleton role="status" aria-label="Loading" className="h-32" />;
  if (dataset.isError) return <ErrorAlert message={errorMessage(dataset.error)} />;

  const stats = [
    { label: 'Rows', icon: Rows3, value: dataset.data.row_count.toLocaleString() },
    { label: 'Columns', icon: Columns3, value: dataset.data.column_count.toLocaleString() },
  ];

  return (
    <Page title={dataset.data.name} description={dataset.data.original_filename}>
      <Link to="/datasets" className={buttonVariants({variant: "outline", size: "sm"})}>
          <ArrowLeft />
          All datasets
        </Link>
      <Link to={`/chat?dataset=${datasetId}`} className={`${buttonVariants({ size: "lg" })} ms-2`}>Ask about this dataset</Link>
      <dl className="grid grid-cols-2 gap-4">
        {stats.map(({ label, value, icon: Icon }) => (
          <Card key={label} className="gap-1 rounded-2xl px-6">
            <dt className="text-muted-foreground flex items-center gap-2 text-sm">
              <Icon className="size-4" />
              {label}
            </dt>
            <dd className="text-3xl font-semibold">{value}</dd>
          </Card>
        ))}
      </dl>
      <Tabs defaultValue="data" key={datasetId}>
        <TabsList>
          <TabsTrigger value="data">
            <Table2 />
            Data
          </TabsTrigger>
          <TabsTrigger value="profile">
            <ChartColumn />
            Profile
          </TabsTrigger>
        </TabsList>
        <TabsContent value="data">
          <DataTable datasetId={datasetId} />
        </TabsContent>
        <TabsContent value="profile">
          <Suspense fallback={<Skeleton className="h-64" />}>
            <ProfileView datasetId={datasetId} />
          </Suspense>
        </TabsContent>
      </Tabs>
    </Page>
  );
}
