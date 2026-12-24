'use client';
import type { Chart, Result } from '../api/ask';
import { EChart } from './EChart';
import { ResultTable } from './ResultTable';

/** A saved result: its headline number, its chart, or a table if it has neither. */
export function ChartBody({ chart, result, label, height = 260 }: { chart: Chart; result: Result; label: string; height?: number }) {
  if (chart.kpi) return <p className="py-4 text-5xl font-semibold tracking-tight wrap-break-word tabular-nums">{chart.kpi.value.toLocaleString()}<span className="text-muted-foreground mt-1 block text-sm font-normal tracking-normal">{chart.kpi.label.replaceAll('_', ' ')}</span></p>;
  if (chart.option) {
    return (
      <>
        <EChart option={chart.option} label={label} height={height} />
        {chart.note && <p className="text-muted-foreground text-sm">{chart.note}</p>}
      </>
    );
  }
  return <ResultTable columns={result.columns.map((c) => c.name)} rows={result.rows} />;
}
