'use client';
import { Copy, LoaderCircle, Play } from 'lucide-react';
import { lazy, Suspense, useEffect, useState } from 'react';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';

import type { Turn } from '../api/ask';
import { ErrorAlert } from './Page';

// Loaded on demand, because ECharts is large.
const EChart = lazy(() => import('./EChart').then((m) => ({ default: m.EChart })));
const STAGES: Record<string, string> = {
  planning: 'Planning', writing_code: 'Writing Python', writing_sql: 'Writing SQL', fixing: 'Fixing the query', running: 'Running', explaining: 'Explaining',
};

export function AnswerCard({ turn, onRun }: { turn: Turn; onRun: (sql: string) => void }) {
  const [sql, setSql] = useState(turn.sql ?? '');
  useEffect(() => setSql(turn.sql ?? ''), [turn.sql]);
  const { result, chart, usage } = turn;

  return (
    <li className="space-y-4">
      <p className="bg-primary text-primary-foreground ml-auto w-fit max-w-[80%] rounded-2xl rounded-br-sm px-4 py-2.5">{turn.question}</p>
      <div className="bg-card space-y-5 rounded-2xl border p-5 shadow-sm">
        {turn.stage && (
          <p role="status" className="text-muted-foreground flex items-center gap-2 text-sm">
            <LoaderCircle className="size-4 animate-spin" />
            {STAGES[turn.stage]}
          </p>
        )}
        {turn.warning && <p className="text-muted-foreground text-sm">{turn.warning}</p>}
        {turn.answer && <p className="whitespace-pre-line">{turn.answer}</p>}
        {turn.python?.charts.map((option, i) => (
          <Suspense key={i} fallback={null}>
            <EChart option={option} label={`Chart ${i + 1} for: ${turn.question}`} height={300} />
          </Suspense>
        ))}
        {turn.python?.tables.map((table, i) => (
          <div key={i} className="max-h-64 overflow-auto rounded-md border">
            <table className="w-full text-sm">
              <thead className="bg-muted">
                <tr>{table.columns.map((name, j) => <th key={j} className="px-3 py-2 text-left">{name}</th>)}</tr>
              </thead>
              <tbody>
                {table.rows.slice(0, 50).map((row, j) => (
                  <tr key={j} className="border-t">
                    {row.map((value, k) => <td key={k} className="px-3 py-1.5">{String(value ?? 'null')}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
        {turn.code && (
          <details>
            <summary className="cursor-pointer text-sm font-medium">Python code</summary>
            <pre className="bg-muted mt-2 overflow-auto rounded-md p-3 text-sm">{turn.code}</pre>
          </details>
        )}
        {turn.error && <ErrorAlert message={turn.error} />}
        {chart?.kpi && (
          <p className="text-3xl font-semibold">
            {chart.kpi.value.toLocaleString()}
            <span className="text-muted-foreground ml-2 text-sm font-normal">{chart.kpi.label}</span>
          </p>
        )}
        {chart?.option && (
          <Suspense fallback={null}>
            <EChart option={chart.option} label={`Chart for: ${turn.question}`} height={300} />
          </Suspense>
        )}
        {chart?.note && <p className="text-muted-foreground text-sm">{chart.note}</p>}
        {result && (
          <div className="max-h-64 overflow-auto rounded-md border">
            <table className="w-full text-sm">
              <thead className="bg-muted sticky top-0">
                <tr>{result.columns.map((c, i) => <th key={i} className="px-3 py-2 text-left">{c.name}</th>)}</tr>
              </thead>
              <tbody>
                {result.rows.slice(0, 50).map((row, i) => (
                  <tr key={i} className="border-t">
                    {row.map((value, j) => <td key={j} className="px-3 py-1.5">{String(value ?? 'null')}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {result && result.rows.length > 50 && <p className="text-muted-foreground text-sm">Showing 50 of {result.rows.length} rows.</p>}
        {turn.sql && (
          <details>
            <summary className="cursor-pointer text-sm font-medium">SQL</summary>
            <textarea
              aria-label="SQL"
              className="bg-muted mt-2 w-full rounded-md border p-3 font-mono text-sm"
              rows={4}
              value={sql}
              onChange={(event) => setSql(event.target.value)}
            />
            <div className="flex gap-2">
              <Button variant="outline" size="sm" onClick={() => void navigator.clipboard.writeText(sql)}>
                <Copy /> Copy
              </Button>
              <Button size="sm" onClick={() => onRun(sql)}>
                <Play /> Run
              </Button>
            </div>
          </details>
        )}
        {usage && (
          <Badge variant="secondary">
            {usage.total_tokens.toLocaleString()} tokens
            {usage.cost_usd === null ? ', cost unknown' : `, $${usage.cost_usd.toFixed(4)}`}
          </Badge>
        )}
      </div>
    </li>
  );
}
