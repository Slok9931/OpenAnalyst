'use client';
import { useQueryClient } from '@tanstack/react-query';
import { ArrowUpRight, KeyRound, PanelRight, Plus, Trash2 } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';

import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from '@/components/ui/alert-dialog';
import { Button, buttonVariants } from '@/components/ui/button';
import { Sheet, SheetContent, SheetHeader, SheetTitle, SheetTrigger } from '@/components/ui/sheet';
import { Segmented } from '@/kit/ui-patterns/segmented';
import { Link } from '@/src/router';

import { readEvents, request, toPatch, type Turn } from '../api/ask';
import { api, type Schemas } from '../api/client';
import { errorMessage } from '../api/errors';
import { useConversations } from '../hooks/useConversations';
import { useDatasetProfile } from '../hooks/useDatasets';
import { useUrlState } from '../hooks/useUrlState';
import { useAskStore } from '../store/askStore';
import { ago } from './ago';
import { AnswerCard } from './AnswerCard';
import { editChart } from './chartEdit';
import { ColumnList } from './ColumnList';
import { Composer, ModelPicker, useChosenModels } from './Composer';
import { ExportMenu } from './ExportMenu';
import { ErrorAlert, PANEL } from './Page';
import { suggestQuestions } from './suggestions';
import { TablePicker } from './TablePicker';

/** The turns of a saved conversation. */
export function toTurns(messages: Schemas['MessageItem'][]): Turn[] {
  const turns: Turn[] = [];
  for (const m of messages) {
    if (m.role === 'user') turns.push({ question: m.content });
    else if (turns.length) {
      const meta = (m.result_metadata ?? {}) as Partial<Turn>;
      Object.assign(turns.at(-1)!, {
        sql: m.sql_query, tables: meta.tables, code: meta.code, python: meta.python, result: meta.result, chart: meta.chart, assumptions: meta.assumptions, usage: meta.usage,
        followUps: (m.result_metadata as { follow_ups?: string[] } | null)?.follow_ups,
        messageId: meta.error ? undefined : m.id, feedback: m.feedback,
        [meta.error ? 'error' : 'answer']: m.content,
      });
    }
  }
  return turns;
}

/** The other datasets that the last query of a conversation read. */
const lastTables = (turns: Turn[]) => Object.values(turns.findLast((turn) => turn.tables && Object.keys(turn.tables).length > 0)?.tables ?? {});

/** Ask about one dataset, with its columns and earlier conversations next to the answers. */
export function AskPanel({ dataset }: { dataset: Schemas['DatasetDetailResponse'] }) {
  const datasetId = dataset.id;
  const queryClient = useQueryClient();
  const { params, set } = useUrlState();
  const { providers, select, providerId, fallbackId } = useChosenModels();
  const profile = useDatasetProfile(datasetId);
  const conversations = useConversations(datasetId).data ?? [];

  const conversationId = params.get('c');
  // The conversation on screen. It differs from the address only while another one is opened.
  const shown = useRef<string | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [loadError, setLoadError] = useState('');
  const [text, setText] = useState('');
  const [also, setAlso] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [deleting, setDeleting] = useState<string | null>(null);
  const [side, setSide] = useState<'columns' | 'history'>('columns');
  const [sheet, setSheet] = useState(false);
  const abort = useRef<AbortController>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLUListElement>(null);

  // Bring the newest question to the top, so its answer is read from the start.
  const count = turns.length;
  useEffect(() => {
    const last = list.current?.lastElementChild;
    if (!last || !scroller.current) return;
    // Not scrollIntoView, which would move the page as well.
    scroller.current.scrollTop += last.getBoundingClientRect().top - scroller.current.getBoundingClientRect().top;
  }, [count]);

  // The address says which conversation is open, so links and the back button work.
  useEffect(() => {
    if (conversationId === shown.current) return;
    abort.current?.abort();
    shown.current = conversationId;
    setBusy(false);
    setTurns([]);
    setLoadError('');
    if (!conversationId) return;
    api.GET('/api/v1/conversations/{conversation_id}', { params: { path: { conversation_id: conversationId } } }).then(
      ({ data }) => {
        if (shown.current !== conversationId) return;
        const saved = toTurns(data!.messages);
        setTurns(saved);
        setAlso(lastTables(saved));
      },
      (error: unknown) => { if (shown.current === conversationId) setLoadError(errorMessage(error)); },
    );
  }, [conversationId]);

  const patch = (index: number, change: Partial<Turn>) =>
    setTurns((all) => all.map((turn, i) => (i === index ? { ...turn, ...change } : turn)));

  async function ask(question: string) {
    if (busy || !providerId) return;
    setText('');
    const chart = turns.at(-1)?.chart;
    const edited = chart && editChart(chart, question);
    if (edited) return patch(turns.length - 1, { chart: edited });

    const index = turns.length;
    const controller = new AbortController();
    abort.current = controller;
    setTurns([...turns, { question, stage: 'planning' }]);
    setBusy(true);
    try {
      const body = { question, provider: select(providerId), fallback: fallbackId ? select(fallbackId) : undefined, conversation_id: conversationId, also };
      const response = await request(`datasets/${datasetId}/ask`, body, controller.signal);
      await readEvents(response, (name, data) => {
        if (controller.signal.aborted) return;
        if (name === 'conversation') {
          shown.current = data.id;
          set({ c: data.id }, 'replace');
        } else patch(index, toPatch(name, data));
      });
    } catch (error) {
      if (!controller.signal.aborted) patch(index, { error: errorMessage(error), stage: undefined });
    }
    if (controller.signal.aborted) return;
    setBusy(false);
    void queryClient.invalidateQueries({ queryKey: ['conversations'] });
  }

  // A question from the home page. The timer lets React's double start in development cancel the first.
  const askLatest = useRef(ask);
  askLatest.current = ask;
  useEffect(() => {
    const timer = setTimeout(() => {
      const { pending } = useAskStore.getState();
      if (pending?.datasetId !== datasetId || !providerId) return;
      useAskStore.setState({ pending: null });
      void askLatest.current(pending.question);
    });
    return () => clearTimeout(timer);
  }, [datasetId, providerId]);
  useEffect(() => () => abort.current?.abort(), []);

  async function run(index: number, sql: string) {
    const { tables } = turns[index];
    try {
      const data = await (await request(`datasets/${datasetId}/query`, { sql, tables })).json();
      patch(index, { ...data, answer: undefined, followUps: undefined, error: undefined, usage: undefined, messageId: undefined });
    } catch (error) {
      patch(index, { error: errorMessage(error) });
    }
  }

  function stop() {
    abort.current?.abort();
    setBusy(false);
    patch(turns.length - 1, { stage: undefined, warning: 'Stopped before the answer finished.' });
    void queryClient.invalidateQueries({ queryKey: ['conversations'] });
  }

  async function remove(id: string) {
    setDeleting(null);
    await api.DELETE('/api/v1/conversations/{conversation_id}', { params: { path: { conversation_id: id } } });
    if (id === conversationId) set({ c: null });
    void queryClient.invalidateQueries({ queryKey: ['conversations'] });
  }

  function open(id: string | null) {
    set({ c: id });
    setSheet(false);
    if (!id) input.current?.focus();
  }

  function addColumn(name: string) {
    setText((old) => `${old}${old && !old.endsWith(' ') ? ' ' : ''}${name} `);
    setSheet(false);
    input.current?.focus();
  }

  const sidePanel = (
    <>
      <Segmented aria-label="Side panel" value={side} onChange={setSide} options={[{ value: 'columns', label: 'Columns' }, { value: 'history', label: 'History' }]} />
      <div className="mt-2 min-h-0 flex-1 overflow-y-auto">
        {side === 'columns' && <ColumnList datasetId={datasetId} onPick={addColumn} />}
        {side === 'history' && conversations.length === 0 && <p className="text-muted-foreground p-2 text-sm">Conversations about this dataset appear here.</p>}
        {side === 'history' && (
          <ul className="space-y-0.5">
            {conversations.map((c) => (
              <li key={c.id} className={`group flex items-center rounded-lg ${c.id === conversationId ? 'bg-accent text-accent-foreground' : 'hover:bg-muted'}`}>
                <button type="button" title={c.title} aria-current={c.id === conversationId ? 'true' : undefined} className="min-w-0 flex-1 px-2 py-1.5 text-left" onClick={() => open(c.id)}>
                  <span className="block truncate text-sm font-medium">{c.title}</span>
                  <span className="text-muted-foreground block text-xs">{ago(c.updated_at)}</span>
                </button>
                <button type="button" aria-label={`Delete ${c.title}`} className="text-muted-foreground hover:text-destructive p-2 opacity-0 group-hover:opacity-100 focus-visible:opacity-100 pointer-coarse:opacity-100" onClick={() => setDeleting(c.id)}><Trash2 className="size-4" /></button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </>
  );

  return (
    <div className="flex h-full min-h-0 gap-6">
      <section aria-label="Conversation" className="flex min-w-0 flex-1 flex-col">
        <div className="mx-auto flex w-full max-w-3xl items-center justify-end gap-2 pb-3">
          {conversationId && turns.length > 0 && !busy && (
            <ExportMenu items={[
              { label: 'Jupyter notebook (.ipynb)', path: `conversations/${conversationId}/export?format=ipynb`, fallback: 'analysis.ipynb' },
              { label: 'Python script (.py)', path: `conversations/${conversationId}/export?format=py`, fallback: 'analysis.py' },
              { label: 'Report (.html)', path: `conversations/${conversationId}/export?format=html`, fallback: 'report.html' },
              { label: 'Print or save as PDF', path: `conversations/${conversationId}/export?format=html` },
            ]} />
          )}
          {(conversationId || turns.length > 0) && <Button variant="outline" onClick={() => open(null)}><Plus /> New conversation</Button>}
          <Sheet open={sheet} onOpenChange={setSheet}>
            <SheetTrigger render={<Button variant="outline" size="icon" className="xl:hidden" aria-label="Columns and history" />}><PanelRight /></SheetTrigger>
            <SheetContent className="w-80">
              <SheetHeader><SheetTitle>{dataset.name}</SheetTitle></SheetHeader>
              <div className="flex min-h-0 flex-1 flex-col px-4 pb-4">{sidePanel}</div>
            </SheetContent>
          </Sheet>
        </div>

        {/* Answers scroll here, above the input, so nothing ever passes behind it. */}
        <div ref={scroller} className="relative min-h-0 flex-1 overflow-y-auto">
          <div className="mx-auto flex min-h-full w-full max-w-3xl flex-col px-1">
            {loadError && <ErrorAlert message={loadError} />}
            {turns.length === 0 && !conversationId && (
              <div className="my-auto space-y-5 py-6">
                <h2 className="text-2xl font-bold">What do you want to know about {dataset.name}?</h2>
                {providers.length === 0 ? (
                  <div className={`${PANEL} flex flex-wrap items-center gap-4 p-5`}>
                    <KeyRound className="text-primary size-5" />
                    <p className="min-w-0 flex-1 basis-60 text-sm">Connect a model to ask questions. The other tabs work without one.</p>
                    <Link to="/settings?tab=providers" className={buttonVariants()}>Connect a model</Link>
                  </div>
                ) : (
                  <ul className={`${PANEL} divide-y overflow-hidden`}>
                    {suggestQuestions(profile.data?.columns ?? []).map((question) => (
                      <li key={question}>
                        <button type="button" className="hover:bg-muted focus-visible:bg-muted group flex w-full items-center justify-between gap-3 px-4 py-3 text-left text-sm outline-none" onClick={() => { setText(question); input.current?.focus(); }}>
                          {question}<ArrowUpRight className="text-muted-foreground size-4 shrink-0" />
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}
            {turns.length > 0 && (
              <ul ref={list} className="space-y-10 pb-4 [&>li:last-child]:min-h-[calc(100svh-27rem-var(--notice,0px))]">
                {turns.map((turn, i) => <AnswerCard key={`${conversationId}-${i}`} turn={turn} datasetId={datasetId} conversationId={conversationId} onRun={(sql) => void run(i, sql)}
                  onAsk={i === turns.length - 1 && !busy && providerId ? (question) => void ask(question) : undefined} />)}
              </ul>
            )}
          </div>
        </div>

        <div className="mx-auto w-full max-w-3xl shrink-0 px-1 pt-3">
          <Composer inputRef={input} value={text} onChange={setText} onSubmit={() => void ask(text.trim())} busy={busy} onStop={stop} disabled={!providerId}
            placeholder={turns.length ? 'Ask a follow-up, or change the chart' : `Ask about ${dataset.name}`}>
            <ModelPicker />
            <TablePicker dataset={dataset} value={also} onChange={setAlso} />
          </Composer>
          <p className="text-muted-foreground mt-2 text-center text-xs">{dataset.masks_personal_data ? 'Personal data in this dataset is hidden from the model.' : 'Your question, column details and result rows are sent to your model provider.'}</p>
        </div>
      </section>

      <aside aria-label="Columns and history" className={`${PANEL} hidden w-72 shrink-0 flex-col p-3 xl:flex`}>{sidePanel}</aside>

      <AlertDialog open={deleting !== null} onOpenChange={(value) => !value && setDeleting(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete this conversation?</AlertDialogTitle>
            <AlertDialogDescription>Its questions and answers are removed for good.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction variant="destructive" onClick={() => void remove(deleting!)}>Delete conversation</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
