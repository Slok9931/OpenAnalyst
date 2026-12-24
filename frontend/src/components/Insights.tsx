'use client';
import { useQuery } from '@tanstack/react-query';
import { ChartNoAxesColumn, ChevronRight, CircleAlert, GitCompareArrows, Lightbulb, SearchX, TrendingUp } from 'lucide-react';

import { Skeleton } from '@/components/ui/skeleton';

import type { Chart } from '../api/ask';
import { api } from '../api/client';
import { errorMessage } from '../api/errors';
import { ChartBody } from './ChartBody';
import { ErrorAlert, PANEL } from './Page';
import { PinButton } from './PinButton';

const KINDS = {
  finding: ['Finding', Lightbulb],
  trend: ['Trend', TrendingUp],
  anomaly: ['Anomaly', CircleAlert],
  correlation: ['Correlation', GitCompareArrows],
  quality: ['Data quality', SearchX],
  overview: ['Overview', ChartNoAxesColumn],
} as const;

export default function Insights({ datasetId }: { datasetId: string }) {
  const insights = useQuery({
    queryKey: ['datasets', datasetId, 'insights'],
    staleTime: Infinity, // The data changes only when it is cleaned, which clears this.
    queryFn: async ({ signal }) => {
      const params = { path: { dataset_id: datasetId } };
      return (await api.GET('/api/v1/datasets/{dataset_id}/insights', { params, signal })).data!.insights;
    },
  });

  if (insights.isPending) return <Skeleton role="status" aria-label="Looking for insights" className="h-64" />;
  if (insights.isError) return <ErrorAlert message={errorMessage(insights.error)} />;
  if (insights.data.length === 0) return <p className={`${PANEL} text-muted-foreground p-8 text-center text-sm`}>This dataset is too small, or has no columns to compare. Insights need at least 10 rows.</p>;

  const plain = insights.data.every((insight) => insight.kind === 'overview' || insight.kind === 'quality');
  return (
    <div className="space-y-4">
      <p className="text-muted-foreground text-sm">{plain && 'No strong pattern stands out, so here is an overview. '}Calculated from the full dataset. No data is sent to a model.</p>
      <ul className="grid gap-4 lg:grid-cols-2">
        {insights.data.map((insight) => {
          const [label, Icon] = KINDS[insight.kind];
          const chart = insight.chart as Chart;
          return (
            <li key={insight.title} className={`${PANEL} min-w-0 space-y-3 p-5`}>
              <p className="text-muted-foreground flex items-center gap-1.5 text-xs font-medium"><Icon className="size-4" />{label}</p>
              <h2 className="text-base font-semibold wrap-break-word">{insight.title}</h2>
              <p className="text-muted-foreground text-sm wrap-break-word">{insight.detail}</p>
              <ChartBody chart={chart} result={insight.result} label={`Chart: ${insight.title}`} height={220} />
              <PinButton item={{ dataset_id: datasetId, title: insight.title, sql: insight.sql, note: insight.detail }} />
              <details className="group">
                <summary className="flex w-fit cursor-pointer list-none items-center gap-1.5 text-sm font-medium [&::-webkit-details-marker]:hidden"><ChevronRight className="text-muted-foreground size-4 transition-transform group-open:rotate-90" />SQL query</summary>
                <pre className="bg-muted mt-2 overflow-auto rounded-md p-3 text-sm whitespace-pre-wrap">{insight.sql}</pre>
              </details>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
