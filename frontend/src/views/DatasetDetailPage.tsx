'use client';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { ChartColumn, Download, Ellipsis, FlaskConical, Lightbulb, MessagesSquare, ShieldCheck, Table2, Trash2, Wrench } from 'lucide-react';
import { useRouter } from 'next/navigation';
import { lazy, Suspense, useState } from 'react';

import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from '@/components/ui/alert-dialog';
import { Button } from '@/components/ui/button';
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu';
import { Skeleton } from '@/components/ui/skeleton';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { useCustomizer } from '@/kit/customizer/customizer-provider';
import { useBreadcrumbLabel } from '@/kit/shell/breadcrumbs';
import { Segmented } from '@/kit/ui-patterns/segmented';
import { useParams } from '@/src/router';

import { api, type Schemas } from '../api/client';
import { download } from '../api/download';
import { errorMessage } from '../api/errors';
import { AskPanel } from '../components/AskPanel';
import { DataTable } from '../components/DataTable';
import { ErrorAlert, PANEL, usePageTitle } from '../components/Page';
import { useDataset } from '../hooks/useDatasets';
import { useUrlState } from '../hooks/useUrlState';

const TABS = [
  ['ask', 'Ask', MessagesSquare],
  ['data', 'Data', Table2],
  ['profile', 'Profile', ChartColumn],
  ['insights', 'Insights', Lightbulb],
  ['analyse', 'Analyse', FlaskConical],
  ['prepare', 'Prepare', Wrench],
] as const;
// Loaded on demand, because ECharts is large.
const PANELS = {
  profile: lazy(() => import('../components/ProfileView')),
  insights: lazy(() => import('../components/Insights')),
  analyse: lazy(() => import('../components/Analyse')),
  clean: lazy(() => import('../components/Cleaning')),
  definitions: lazy(() => import('../components/Definitions')),
  privacy: lazy(() => import('../components/Privacy')),
};
// Pages of the Prepare tab, each with its own address.
const PREPARE = [{ value: 'clean', label: 'Clean' }, { value: 'definitions', label: 'Definitions' }, { value: 'privacy', label: 'Privacy' }] as const;

function Panel({ id, datasetId }: { id: keyof typeof PANELS; datasetId: string }) {
  const Content = PANELS[id];
  return <Suspense fallback={<Skeleton className="h-64" />}><Content datasetId={datasetId} /></Suspense>;
}

function Workspace({ dataset }: { dataset: Schemas['DatasetDetailResponse'] }) {
  const { id, name, original_filename, row_count, column_count, masks_personal_data } = dataset;
  const router = useRouter();
  const queryClient = useQueryClient();
  const { params, set } = useUrlState();
  const [deleting, setDeleting] = useState(false);
  // The screen minus the header and page padding (and the breadcrumb row in the top-bar layout).
  const height = useCustomizer((state) => state.layout) === 'top' ? 'h-[calc(100svh-8.75rem-var(--notice,0px))]' : 'h-[calc(100svh-5.5rem-var(--notice,0px))] md:h-[calc(100svh-7.5rem-var(--notice,0px))]';

  const asked = params.get('tab') ?? 'ask';
  const page = asked in PANELS || asked === 'data' ? asked : 'ask';
  const step = PREPARE.find((p) => p.value === page)?.value;
  const tab = step ? 'prepare' : page;

  const remove = useMutation({
    mutationFn: () => api.DELETE('/api/v1/datasets/{dataset_id}', { params: { path: { dataset_id: id } } }),
    onSuccess: () => {
      router.replace('/datasets');
      for (const key of ['datasets', 'conversations', 'dashboards']) void queryClient.invalidateQueries({ queryKey: [key], exact: key === 'datasets' });
    },
  });
  const save = useMutation({ mutationFn: () => download(`datasets/${id}/download`, 'dataset.parquet') });
  const error = remove.error ?? save.error;

  return (
    <Tabs value={tab} onValueChange={(value) => set({ tab: value === 'ask' ? null : value === 'prepare' ? 'clean' : String(value) })}
      className={`mx-auto w-full max-w-7xl gap-0 ${tab === 'ask' ? height : ''}`}>
      <header className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h1 className="text-xl font-bold wrap-break-word sm:text-2xl">{name}</h1>
          <p className="text-muted-foreground flex flex-wrap gap-x-3 text-sm tabular-nums">
            <span>{original_filename}</span><span>{row_count.toLocaleString()} rows</span><span>{column_count.toLocaleString()} columns</span>
            {masks_personal_data && <span className="flex items-center gap-1"><ShieldCheck className="size-4" />Personal data hidden from models</span>}
          </p>
        </div>
        <DropdownMenu>
          <DropdownMenuTrigger render={<Button variant="ghost" size="icon" aria-label="Dataset actions" />}><Ellipsis /></DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-auto">
            <DropdownMenuItem onClick={() => save.mutate()}><Download /> Download (.parquet)</DropdownMenuItem>
            <DropdownMenuItem variant="destructive" onClick={() => setDeleting(true)}><Trash2 /> Delete dataset</DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </header>
      {error && <div className="pt-3"><ErrorAlert message={errorMessage(error)} /></div>}
      {row_count === 0 && <p role="status" className={`${PANEL} mt-3 p-3 text-sm`}>This dataset has columns but no rows, so there is nothing to ask about or chart. Check the file and upload it again.</p>}
      <TabsList variant="line" className="mt-3 mb-4 w-full shrink-0 justify-start overflow-x-auto border-b pb-1">
        {TABS.map(([value, label, Icon]) => <TabsTrigger key={value} value={value} className="flex-none px-3"><Icon />{label}</TabsTrigger>)}
      </TabsList>
      {/* Kept while other tabs are open, so that an answer can finish. */}
      <TabsContent value="ask" keepMounted className="min-h-0 data-hidden:hidden"><AskPanel dataset={dataset} /></TabsContent>
      <TabsContent value="data"><DataTable datasetId={id} /></TabsContent>
      {(['profile', 'insights', 'analyse'] as const).map((value) => <TabsContent key={value} value={value}><Panel id={value} datasetId={id} /></TabsContent>)}
      <TabsContent value="prepare" className="space-y-4">
        {step && <Segmented aria-label="Prepare" className="max-w-sm" value={step} onChange={(value) => set({ tab: value })} options={[...PREPARE]} />}
        {step && <Panel id={step} datasetId={id} />}
      </TabsContent>

      <AlertDialog open={deleting} onOpenChange={setDeleting}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete {name}?</AlertDialogTitle>
            <AlertDialogDescription>The file, its conversations and its pinned charts are removed for good.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction variant="destructive" disabled={remove.isPending} onClick={() => { setDeleting(false); remove.mutate(); }}>Delete dataset</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </Tabs>
  );
}

export function DatasetDetailPage() {
  const { datasetId = '' } = useParams();
  const dataset = useDataset(datasetId);
  useBreadcrumbLabel(dataset.data?.name ?? null);
  usePageTitle(dataset.data?.name);
  if (dataset.isPending) return <Skeleton role="status" aria-label="Loading" className="h-32" />;
  if (dataset.isError) return <ErrorAlert message={errorMessage(dataset.error)} />;
  return <Workspace key={datasetId} dataset={dataset.data} />;
}
