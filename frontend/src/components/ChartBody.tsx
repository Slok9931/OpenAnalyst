'use client';
import type { Chart, Result } from '../api/ask';
import { EChart } from './EChart';
import { ResultTable } from './ResultTable';

/** A saved result: its headline number, its chart, or a table if it has neither. */
export function ChartBody({ chart, result, label, height = 260 }: { chart: Chart; result: Result; label: string; height?: number }) {
  if (chart.kpi) return <p className="py-4 text-4xl font-semibold wrap-break-word">{chart.kpi.value.toLocaleString()}<span className="text-muted-foreground ml-2 text-sm font-normal">{chart.kpi.label}</span></p>;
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
