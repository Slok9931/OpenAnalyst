'use client';
import { useQuery } from '@tanstack/react-query';
import { ChevronRight, CircleAlert, GitCompareArrows, Lightbulb, SearchX, TrendingUp } from 'lucide-react';

import { Skeleton } from '@/components/ui/skeleton';

import type { Chart } from '../api/ask';
import { api } from '../api/client';
import { errorMessage } from '../api/errors';
import { EChart } from './EChart';
import { ErrorAlert, PANEL } from './Page';
import { ResultTable } from './ResultTable';

const KINDS = {
  finding: ['Finding', Lightbulb],
  trend: ['Trend', TrendingUp],
  anomaly: ['Anomaly', CircleAlert],
  correlation: ['Correlation', GitCompareArrows],
  quality: ['Data quality', SearchX],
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
  if (insights.data.length === 0) return <p className={`${PANEL} text-muted-foreground p-8 text-center text-sm`}>Nothing stands out in this data. Ask a question in Chat to look closer.</p>;

  return (
    <div className="space-y-4">
      <p className="text-muted-foreground text-sm">Calculated from the full dataset. No data is sent to a model.</p>
      <ul className="grid items-start gap-4 lg:grid-cols-2">
        {insights.data.map((insight) => {
          const [label, Icon] = KINDS[insight.kind];
          const chart = insight.chart as Chart;
          return (
            <li key={insight.title} className={`${PANEL} min-w-0 space-y-3 p-5`}>
              <p className="text-muted-foreground flex items-center gap-1.5 text-xs font-medium"><Icon className="size-4" />{label}</p>
              <h2 className="font-semibold wrap-break-word">{insight.title}</h2>
              <p className="text-muted-foreground text-sm wrap-break-word">{insight.detail}</p>
              {chart.option
                ? <EChart option={chart.option} label={`Chart: ${insight.title}`} height={220} />
                : <ResultTable columns={insight.result.columns.map((c) => c.name)} rows={insight.result.rows} />}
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
