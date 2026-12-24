'use client';
import { GitCompareArrows, LoaderCircle, Square } from 'lucide-react';
import { type FormEvent, useEffect, useRef, useState } from 'react';

import { Dropdown } from '@/components/dropdown';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Input } from '@/components/ui/input';
import { Link } from '@/src/router';

import { type Chart, readEvents, request, type Result } from '../api/ask';
import { errorMessage } from '../api/errors';
import { ChartBody } from '../components/ChartBody';
import { ErrorAlert, Page, PANEL } from '../components/Page';
import { PinButton } from '../components/PinButton';
import { UpgradeNotice } from '../components/UpgradeNotice';
import { useLimits } from '../hooks/useBilling';
import { useDatasets } from '../hooks/useDatasets';
import { useSavedProviders } from '../hooks/useProviders';

const MAX_MODELS = 4;
const STAGES: Record<string, string> = { waiting: 'Waiting for its turn', writing_sql: 'Writing SQL', running: 'Running', fixing: 'Fixing the query' };

interface Outcome {
  sql: string | null;
  result: Result | null;
  row_count: number;
  chart: Chart | null;
  refusal: string | null;
  error: string | null;
  latency_ms: number;
  total_tokens: number;
  cost_usd: number | null;
}
interface Entry { name: string; model: string; stage?: string; outcome?: Outcome }
interface Run { question: string; datasetId: string; entries: Entry[]; groups?: number[][]; error?: string }

/** "Same result as A and B", or that no other model agrees. */
export function agreement(names: string[], groups: number[][], index: number): string | null {
  const group = groups.find((g) => g.includes(index));
  if (!group || groups.flat().length < 2) return null;
  const others = group.filter((i) => i !== index).map((i) => names[i]);
  return others.length ? `Same result as ${others.join(' and ')}` : 'Different result';
}

export function ComparePage() {
  const canCompare = useLimits()?.compare_models ?? true;
  const listed = useDatasets();
  const datasets = listed.data?.items ?? [];
  const { providers, select } = useSavedProviders();
  const [chosenDataset, setDataset] = useState('');
  const datasetId = chosenDataset || datasets[0]?.id || '';
  const [picked, setPicked] = useState<string[] | null>(null);
  const chosen = (picked ?? providers.slice(0, 2).map((p) => p.id)).filter((id) => providers.some((p) => p.id === id));
  const [question, setQuestion] = useState('');
  const [run, setRun] = useState<Run | null>(null);
  const [busy, setBusy] = useState(false);
  const abort = useRef<AbortController>(null);
  useEffect(() => () => abort.current?.abort(), []);

  const patch = (index: number, change: Partial<Entry>) =>
    setRun((r) => r && { ...r, entries: r.entries.map((entry, i) => (i === index ? { ...entry, ...change } : entry)) });

  async function submit(event: FormEvent) {
    event.preventDefault();
    const controller = new AbortController();
    abort.current = controller;
    const entries = chosen.map((id) => providers.find((p) => p.id === id)!).map(({ name, model }) => ({ name, model, stage: 'waiting' }));
    setRun({ question: question.trim(), datasetId, entries });
    setBusy(true);
    try {
      const response = await request(`datasets/${datasetId}/compare`, { question, providers: chosen.map(select) }, controller.signal);
      await readEvents(response, (name, data) => {
        if (controller.signal.aborted) return;
        if (name === 'stage') patch(data.index, { stage: data.stage });
        if (name === 'outcome') patch(data.index, { stage: undefined, outcome: data });
        if (name === 'agreement') setRun((r) => r && { ...r, groups: data.groups });
      });
    } catch (error) {
      if (controller.signal.aborted) return;
      setRun((r) => r && { ...r, error: errorMessage(error), entries: r.entries.map((entry) => ({ ...entry, stage: undefined })) });
    }
    if (!controller.signal.aborted) setBusy(false);
  }

  function stop() {
    abort.current?.abort();
    setBusy(false);
    setRun((r) => r && { ...r, entries: r.entries.map((entry) => ({ ...entry, stage: undefined })) });
  }

  return (
    <Page title="Compare models" description="Ask several models the same question and see their SQL, results, cost and speed next to each other.">
      {listed.isError && <ErrorAlert message={errorMessage(listed.error)} />}
      {!canCompare && <UpgradeNotice>Comparing models is part of Pro.</UpgradeNotice>}
      <form onSubmit={submit} className={`${PANEL} space-y-4 p-5`}>
        <div className="flex flex-wrap gap-3">
          <div className="text-sm font-medium">Dataset
            <Dropdown className="mt-1 w-56" label="Dataset" placeholder="No dataset" value={datasetId} onChange={setDataset} options={datasets.map((d) => ({ value: d.id, label: d.name }))} />
          </div>
          <label className="min-w-0 flex-1 basis-64 text-sm font-medium">Question
            <Input className="mt-1" required maxLength={2000} placeholder="What is the total by region?" value={question} onChange={(event) => setQuestion(event.target.value)} />
          </label>
        </div>
        <fieldset className="space-y-2">
          <legend className="text-sm font-medium">Models (2 to {MAX_MODELS})</legend>
          {providers.length < 2 && <p className="text-muted-foreground text-sm">You need at least two saved models. <Link to="/settings?tab=providers" className="text-primary underline underline-offset-4">Add one in Settings</Link></p>}
          <div className="flex flex-wrap gap-x-5 gap-y-2">
            {providers.map((p) => (
              <label key={p.id} className="flex items-center gap-2 text-sm">
                <Checkbox checked={chosen.includes(p.id)} disabled={!chosen.includes(p.id) && chosen.length >= MAX_MODELS}
                  onCheckedChange={(checked) => setPicked(checked ? [...chosen, p.id] : chosen.filter((id) => id !== p.id))} />
                {p.name} <span className="text-muted-foreground">{p.model}</span>
              </label>
            ))}
          </div>
        </fieldset>
        <div className="flex flex-wrap items-center gap-3">
          {busy
            ? <Button type="button" variant="outline" size="lg" onClick={stop}><Square /> Stop</Button>
            : <Button type="submit" size="lg" disabled={!canCompare || !datasetId || !question.trim() || chosen.length < 2}><GitCompareArrows /> Compare</Button>}
          <p className="text-muted-foreground text-xs">Your question and column details are sent to every model you pick, and each one costs its usual price. Local models run one after the other.</p>
        </div>
      </form>

      {!run && providers.length >= 2 && <p className="text-muted-foreground py-10 text-center text-sm">The answers appear here side by side, with a note on which models agree.</p>}
      {run?.error && <ErrorAlert message={run.error} />}
      {run && !run.error && (
        <ul className="grid items-start gap-4 lg:grid-cols-2">
          {run.entries.map(({ name, model, stage, outcome }, index) => {
            const verdict = run.groups && agreement(run.entries.map((e) => e.name), run.groups, index);
            return (
              <li key={index} className={`${PANEL} min-w-0 space-y-3 p-4`}>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h2 className="font-semibold wrap-break-word">{name} <span className="text-muted-foreground text-sm font-normal">{model}</span></h2>
                  {verdict && <Badge variant={verdict.startsWith('Same') ? 'secondary' : 'outline'}>{verdict}</Badge>}
                </div>
                {stage && <p role="status" className="text-muted-foreground flex items-center gap-2 text-sm"><LoaderCircle className="size-4 animate-spin" /> {STAGES[stage] ?? stage}</p>}
                {!stage && !outcome && <p className="text-muted-foreground text-sm">Stopped before it finished.</p>}
                {outcome && (
                  <>
                    <p className="text-muted-foreground text-sm">
                      {(outcome.latency_ms / 1000).toFixed(1)} s, {outcome.total_tokens.toLocaleString()} tokens, {outcome.cost_usd === null ? 'cost unknown' : `$${outcome.cost_usd.toFixed(4)}`}
                    </p>
                    {outcome.error && <ErrorAlert message={outcome.error} />}
                    {outcome.refusal && <p className="whitespace-pre-line">{outcome.refusal}</p>}
                    {outcome.chart && outcome.result && <ChartBody chart={outcome.chart} result={outcome.result} label={`Chart from ${name}`} />}
                    {outcome.sql && <pre className="bg-muted overflow-auto rounded-md p-3 text-xs whitespace-pre-wrap">{outcome.sql}</pre>}
                    {outcome.sql && outcome.result && <PinButton item={{ dataset_id: run.datasetId, title: run.question, sql: outcome.sql }} />}
                  </>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </Page>
  );
}
