'use client';
import { ChartColumn } from 'lucide-react';
import { type ReactNode, useMemo } from 'react';

import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';

import type { Schemas } from '../api/client';
import { errorMessage } from '../api/errors';
import { useDatasetCharts, useDatasetProfile } from '../hooks/useDatasets';
import { barsOption, format, heatmapOption, histogramOption } from './chartOptions';
import { EChart } from './EChart';
import { ErrorAlert } from './Page';

function ChartCard({ title, children }: { title: string; children: ReactNode }) {
  return (
    <Card className="min-w-0 gap-2">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <ChartColumn className="text-muted-foreground size-4 shrink-0" />
          <span className="truncate">{title}</span>
        </CardTitle>
      </CardHeader>
      <CardContent>{children}</CardContent>
    </Card>
  );
}

function Empty({ children }: { children: ReactNode }) {
  return <p className="text-muted-foreground text-sm">{children}</p>;
}

function Charts(props: {
  profile: Schemas['DatasetProfileResponse'];
  charts: Schemas['DatasetChartsResponse'];
}) {
  const { profile, charts } = props;

  // Options are memoised so that charts are not rebuilt on every render.
  const { missing, categories, histograms, heatmap } = useMemo(() => {
    const missing = profile.columns
      .filter((column) => column.null_count > 0)
      .sort((a, b) => b.null_pct - a.null_pct);
    return {
      missing: {
        columns: missing,
        option: barsOption(
          missing.map((column) => column.name),
          missing.map((column) => column.null_pct),
          '%',
        ),
      },
      categories: profile.columns
        .filter((c) => c.semantic_type === 'category' || c.semantic_type === 'boolean')
        .flatMap(({ name, top_values: top = [] }) => {
          if (top.length === 0) return [];
          const labels = top.map((item) => String(item.value));
          const counts = top.map((item) => item.count);
          const summary = `${name}: ${labels[0]} is most common, ${format(counts[0])} rows`;
          return [{ name, summary, option: barsOption(labels, counts) }];
        }),
      histograms: charts.histograms.map((histogram) => ({
        name: histogram.name,
        summary: `${histogram.name}: values from ${format(histogram.bins[0].start)} to ${format(histogram.bins.at(-1)!.end)}`,
        option: histogramOption(histogram),
      })),
      heatmap: charts.correlation && heatmapOption(charts.correlation),
    };
  }, [profile, charts]);

  return (
    <div className="space-y-4">
      <ChartCard title="Missing values">
        {missing.columns.length === 0 ? (
          <Empty>No missing values.</Empty>
        ) : (
          <EChart
            option={missing.option}
            height={Math.max(160, missing.columns.length * 28 + 40)}
            label={`Missing values: ${missing.columns.map((c) => `${c.name} ${c.null_pct}%`).join(', ')}`}
          />
        )}
      </ChartCard>

      {charts.omitted_columns > 0 && (
        <Empty>{charts.omitted_columns} more numeric columns are not charted.</Empty>
      )}
      <div className="grid gap-4 lg:grid-cols-2">
        {histograms.map((item) => (
          <ChartCard key={item.name} title={`Distribution of ${item.name}`}>
            <EChart option={item.option} label={item.summary} />
          </ChartCard>
        ))}
        {categories.map((item) => (
          <ChartCard key={item.name} title={`Top values in ${item.name}`}>
            <EChart option={item.option} label={item.summary} />
          </ChartCard>
        ))}
      </div>

      <ChartCard title="Correlation">
        {heatmap ? (
          <EChart
            option={heatmap}
            height={Math.max(320, charts.correlation!.columns.length * 28 + 120)}
            label={`Correlation heatmap of ${charts.correlation!.columns.join(', ')}`}
          />
        ) : (
          <Empty>At least two varying numeric columns are needed.</Empty>
        )}
      </ChartCard>
    </div>
  );
}

export default function ProfileView({ datasetId }: { datasetId: string }) {
  const profile = useDatasetProfile(datasetId);
  const charts = useDatasetCharts(datasetId);
  const error = profile.error ?? charts.error;

  if (profile.data && charts.data) return <Charts profile={profile.data} charts={charts.data} />;
  if (error) return <ErrorAlert message={errorMessage(error)} />;
  return <Skeleton role="status" aria-label="Loading profile" className="h-64" />;
}
