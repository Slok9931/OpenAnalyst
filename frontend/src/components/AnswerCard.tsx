'use client';
import { Check, ChevronRight, Copy, LoaderCircle, Play } from 'lucide-react';
import { lazy, Suspense, useEffect, useState } from 'react';

import { Button } from '@/components/ui/button';

import type { Turn } from '../api/ask';
import { FeedbackBar } from './FeedbackBar';
import { ErrorAlert, PANEL } from './Page';
import { PinButton } from './PinButton';
import { ResultTable } from './ResultTable';

// Loaded on demand, because ECharts is large.
const EChart = lazy(() => import('./EChart').then((m) => ({ default: m.EChart })));
const STAGES: Record<string, string> = {
  planning: 'Planning', writing_code: 'Writing Python', writing_sql: 'Writing SQL', fixing: 'Fixing the query', escalating: 'Asking the backup model', running: 'Running', explaining: 'Explaining',
};

const SUMMARY = 'flex w-fit cursor-pointer list-none items-center gap-1.5 text-sm font-medium [&::-webkit-details-marker]:hidden';
const CHEVRON = 'text-muted-foreground size-4 transition-transform group-open:rotate-90';

export function AnswerCard({ turn, conversationId, datasetId, onRun }: { turn: Turn; datasetId: string; conversationId: string | null; onRun: (sql: string) => void }) {
  const [sql, setSql] = useState(turn.sql ?? '');
  useEffect(() => setSql(turn.sql ?? ''), [turn.sql]);
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const timer = setTimeout(() => setCopied(false), 1500);
    return () => clearTimeout(timer);
  }, [copied]);
  const { result, chart, usage } = turn;

  return (
    <li className="space-y-3">
      <p className="bg-primary text-primary-foreground ml-auto w-fit max-w-[85%] rounded-2xl rounded-br-sm px-4 py-2.5 whitespace-pre-wrap wrap-break-word">{turn.question}</p>
      <div className={`${PANEL} min-w-0 space-y-4 p-4 sm:p-5`}>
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
        {turn.python?.tables.map((table, i) => <ResultTable key={i} columns={table.columns} rows={table.rows} />)}
        {turn.code && (
          <details className="group">
            <summary className={SUMMARY}><ChevronRight className={CHEVRON} />Python code</summary>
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
        {result && <ResultTable columns={result.columns.map((c) => c.name)} rows={result.rows} />}
        {turn.assumptions && turn.assumptions.length > 0 && (
          <details className="group" open>
            <summary className={SUMMARY}><ChevronRight className={CHEVRON} />Assumptions</summary>
            <ul className="text-muted-foreground mt-2 list-disc space-y-1 ps-6 text-sm">
              {turn.assumptions.map((item) => <li key={item.text} className="wrap-break-word">{item.text}</li>)}
            </ul>
          </details>
        )}
        {turn.sql && (
          <details className="group">
            <summary className={SUMMARY}><ChevronRight className={CHEVRON} />SQL query</summary>
            <textarea
              aria-label="SQL"
              className="bg-muted focus-visible:ring-ring/50 mt-2 w-full resize-y rounded-lg border p-3 font-mono text-sm outline-none focus-visible:ring-3"
              rows={4}
              value={sql}
              onChange={(event) => setSql(event.target.value)}
            />
            <div className="mt-2 flex gap-2">
              <Button variant="outline" size="sm" onClick={() => void navigator.clipboard.writeText(sql).then(() => setCopied(true))}>
                {copied ? <><Check /> Copied</> : <><Copy /> Copy</>}
              </Button>
              <Button size="sm" onClick={() => onRun(sql)}>
                <Play /> Run
              </Button>
            </div>
          </details>
        )}
        {result && turn.sql && !turn.stage && <PinButton key={turn.sql} item={{ dataset_id: datasetId, title: turn.question, sql: turn.sql, note: turn.answer }} />}
        {conversationId && turn.messageId && <FeedbackBar key={turn.messageId} conversationId={conversationId} messageId={turn.messageId} sql={turn.sql} initial={turn.feedback} />}
        {usage && (
          <p className="text-muted-foreground border-t pt-3 text-xs">
            {usage.total_tokens.toLocaleString()} tokens
            {usage.cost_usd === null ? ', cost unknown' : `, $${usage.cost_usd.toFixed(4)}`}
          </p>
        )}
      </div>
    </li>
  );
}
