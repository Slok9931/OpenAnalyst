'use client';
import { ArrowUpRight, ChartColumn, Check, Code, Copy, Info, LoaderCircle, Play, Table2 } from 'lucide-react';
import { lazy, Suspense, useEffect, useState } from 'react';

import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { Segmented } from '@/kit/ui-patterns/segmented';

import type { Turn } from '../api/ask';
import { FeedbackBar } from './FeedbackBar';
import { ErrorAlert, PANEL } from './Page';
import { PinButton } from './PinButton';
import { ResultTable } from './ResultTable';
import { RichText } from './RichText';

// Loaded on demand, because ECharts is large.
const EChart = lazy(() => import('./EChart').then((m) => ({ default: m.EChart })));
const STAGES: Record<string, string> = {
  planning: 'Planning', writing_code: 'Writing Python', writing_sql: 'Writing SQL', fixing: 'Fixing the query', escalating: 'Asking the backup model', running: 'Running', explaining: 'Explaining',
};
type View = 'chart' | 'table' | 'code';

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const timer = setTimeout(() => setCopied(false), 1500);
    return () => clearTimeout(timer);
  }, [copied]);
  return (
    <Button variant="outline" size="sm" onClick={() => void navigator.clipboard.writeText(text).then(() => setCopied(true))}>
      {copied ? <><Check /> Copied</> : <><Copy /> Copy</>}
    </Button>
  );
}

/** The chart, the rows and the query of one answer, one at a time in the same frame. */
function Evidence({ turn, onRun }: { turn: Turn; onRun: (sql: string) => void }) {
  const { chart, result, python } = turn;
  const [sql, setSql] = useState(turn.sql ?? '');
  useEffect(() => setSql(turn.sql ?? ''), [turn.sql]);

  const tables = result ? [{ columns: result.columns.map((c) => c.name), rows: result.rows }] : (python?.tables ?? []);
  const options = chart?.option ? [chart.option] : (python?.charts ?? []);
  const views = [
    ...(options.length || chart?.kpi ? [{ value: 'chart' as View, label: 'Chart', icon: ChartColumn }] : []),
    ...(tables.length ? [{ value: 'table' as View, label: 'Table', icon: Table2 }] : []),
    ...(turn.sql || turn.code ? [{ value: 'code' as View, label: turn.code ? 'Python' : 'SQL', icon: Code }] : []),
  ];
  const [chosen, setView] = useState<View | null>(null);
  const view = views.find((v) => v.value === chosen)?.value ?? views[0]?.value;
  if (!view) return null;

  return (
    <div className={`${PANEL} min-w-0`}>
      <div className="flex items-center justify-between gap-3 border-b p-2">
        <Segmented aria-label="Show" value={view} onChange={setView} options={views} className="w-auto" />
        {result && <span className="text-muted-foreground pe-2 text-xs tabular-nums">{result.rows.length.toLocaleString()} {result.rows.length === 1 ? 'row' : 'rows'}</span>}
      </div>
      <div className="space-y-4 p-4">
        {view === 'chart' && chart?.kpi && (
          <p className="py-3 text-5xl font-semibold tracking-tight wrap-break-word tabular-nums">
            {chart.kpi.value.toLocaleString()}
            <span className="text-muted-foreground mt-1 block text-sm font-normal tracking-normal">{chart.kpi.label.replaceAll('_', ' ')}</span>
          </p>
        )}
        {view === 'chart' && options.map((option, i) => (
          <Suspense key={i} fallback={<Skeleton className="h-75" />}>
            <EChart option={option} label={`Chart${options.length > 1 ? ` ${i + 1}` : ''} for: ${turn.question}`} height={300} />
          </Suspense>
        ))}
        {view === 'chart' && chart?.note && <p className="text-muted-foreground text-sm">{chart.note}</p>}
        {view === 'table' && tables.map((table, i) => <ResultTable key={i} columns={table.columns} rows={table.rows} />)}
        {view === 'code' && turn.code && <><pre className="bg-muted overflow-auto rounded-lg p-3 text-sm">{turn.code}</pre><CopyButton text={turn.code} /></>}
        {view === 'code' && !turn.code && (
          <>
            <textarea aria-label="SQL" spellCheck={false} rows={4} value={sql} onChange={(event) => setSql(event.target.value)}
              className="bg-muted focus-visible:ring-ring/50 field-sizing-content w-full resize-y rounded-lg border p-3 font-mono text-sm outline-none focus-visible:ring-3" />
            <div className="flex gap-2">
              <Button size="sm" onClick={() => { setView(null); onRun(sql); }}><Play /> Run</Button>
              <CopyButton text={sql} />
            </div>
          </>
        )}
      </div>
    </div>
  );
}

interface Props { turn: Turn; datasetId: string; conversationId: string | null; onRun: (sql: string) => void; onAsk?: (question: string) => void }

export function AnswerCard({ turn, conversationId, datasetId, onRun, onAsk }: Props) {
  const { result, usage } = turn;
  return (
    <li className="space-y-4">
      <h2 className="bg-accent text-accent-foreground ms-auto w-fit max-w-[85%] rounded-2xl rounded-ee-md px-4 py-2.5 text-base font-medium tracking-normal whitespace-pre-wrap wrap-break-word">{turn.question}</h2>
      {/* Read out as it changes: the step being worked on, then the answer. */}
      <div aria-live="polite" className="space-y-4">
      {turn.stage && (
        <p className="text-muted-foreground flex items-center gap-2 text-sm">
          <LoaderCircle className="size-4 animate-spin" />{STAGES[turn.stage]}
        </p>
      )}
      {turn.warning && <p className="text-muted-foreground text-sm">{turn.warning}</p>}
      {turn.answer && <RichText text={turn.answer} className="text-base leading-relaxed" />}
      </div>
      {turn.error && <ErrorAlert message={turn.error} />}
      <Evidence turn={turn} onRun={onRun} />
      {turn.assumptions && turn.assumptions.length > 0 && (
        <div className="text-muted-foreground flex gap-2 text-sm">
          <Info aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
          <div className="min-w-0">
            <h3 className="sr-only">Assumptions</h3>
            <ul className="space-y-1">{turn.assumptions.map((item) => <li key={item.text} className="wrap-break-word">{item.text}</li>)}</ul>
          </div>
        </div>
      )}
      {!turn.stage && (
        <div className="flex flex-wrap items-center gap-2">
          {result && turn.sql && <PinButton key={turn.sql} item={{ dataset_id: datasetId, title: turn.question, sql: turn.sql, tables: turn.tables, note: turn.answer }} />}
          {conversationId && turn.messageId && <FeedbackBar key={turn.messageId} conversationId={conversationId} messageId={turn.messageId} sql={turn.sql} joined={Object.keys(turn.tables ?? {}).length > 0} initial={turn.feedback} />}
          {usage && (
            <p className="text-muted-foreground ms-auto text-xs tabular-nums">
              {usage.total_tokens.toLocaleString()} tokens{usage.cost_usd === null ? ', cost unknown' : `, $${usage.cost_usd.toFixed(4)}`}
            </p>
          )}
        </div>
      )}
      {!turn.stage && onAsk && turn.followUps && turn.followUps.length > 0 && (
        <div>
          <h3 className="text-muted-foreground mb-1 text-sm font-medium">{turn.sql ? 'Ask next' : 'Pick one'}</h3>
          <ul className={`${PANEL} divide-y overflow-hidden`}>
            {turn.followUps.map((question) => (
              <li key={question}>
                <button type="button" className="hover:bg-muted focus-visible:bg-muted flex w-full items-center justify-between gap-3 px-4 py-2.5 text-left text-sm outline-none" onClick={() => onAsk(question)}>
                  <span className="min-w-0 wrap-break-word">{question}</span><ArrowUpRight className="text-muted-foreground size-4 shrink-0" />
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </li>
  );
}
