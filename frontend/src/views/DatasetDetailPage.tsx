'use client';
import { ArrowLeft, BookOpen, ChartColumn, FlaskConical, Lightbulb, MessagesSquare, ShieldCheck, Sparkles, Table2 } from 'lucide-react';
import { lazy, Suspense } from 'react';
import { Link, useParams } from '@/src/router';

import { buttonVariants } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';

import { useBreadcrumbLabel } from '@/kit/shell/breadcrumbs';

import { errorMessage } from '../api/errors';
import { DataTable } from '../components/DataTable';
import { ErrorAlert, Page } from '../components/Page';
import { useDataset } from '../hooks/useDatasets';

const TABS = [
  ['data', 'Data', Table2],
  ['profile', 'Profile', ChartColumn],
  ['insights', 'Insights', Lightbulb],
  ['analyse', 'Analyse', FlaskConical],
  ['clean', 'Clean', Sparkles],
  ['definitions', 'Definitions', BookOpen],
  ['privacy', 'Privacy', ShieldCheck],
] as const;
// Loaded on demand, because ECharts is large.
const PANELS = [
  ['profile', lazy(() => import('../components/ProfileView'))],
  ['insights', lazy(() => import('../components/Insights'))],
  ['analyse', lazy(() => import('../components/Analyse'))],
  ['clean', lazy(() => import('../components/Cleaning'))],
  ['definitions', lazy(() => import('../components/Definitions'))],
  ['privacy', lazy(() => import('../components/Privacy'))],
] as const;

export function DatasetDetailPage() {
  const { datasetId = '' } = useParams();
  const dataset = useDataset(datasetId);

  useBreadcrumbLabel(dataset.data?.name ?? null);

  if (dataset.isPending) return <Skeleton role="status" aria-label="Loading" className="h-32" />;
  if (dataset.isError) return <ErrorAlert message={errorMessage(dataset.error)} />;

  const { name, original_filename, row_count, column_count } = dataset.data;

  return (
    <Page
      title={name}
      description={`${original_filename}, ${row_count.toLocaleString()} rows, ${column_count.toLocaleString()} columns`}
      actions={
        <>
          <Link to="/datasets" className={buttonVariants({ variant: 'outline', size: 'lg' })}><ArrowLeft />All datasets</Link>
          <Link to={`/chat?dataset=${datasetId}`} className={buttonVariants({ size: 'lg' })}><MessagesSquare />Ask about this dataset</Link>
        </>
      }
    >
      <Tabs defaultValue={new URLSearchParams(window.location.search).get('tab') ?? 'data'} key={datasetId} className="gap-4">
        <TabsList variant="line" className="w-full justify-start overflow-x-auto border-b pb-1">
          {TABS.map(([id, label, Icon]) => <TabsTrigger key={id} value={id} className="flex-none px-3"><Icon />{label}</TabsTrigger>)}
        </TabsList>
        <TabsContent value="data">
          <DataTable datasetId={datasetId} />
        </TabsContent>
        {PANELS.map(([id, Panel]) => (
          <TabsContent key={id} value={id}>
            <Suspense fallback={<Skeleton className="h-64" />}><Panel datasetId={datasetId} /></Suspense>
          </TabsContent>
        ))}
      </Tabs>
    </Page>
  );
}
