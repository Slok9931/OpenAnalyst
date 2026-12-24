'use client';
import { Dropdown } from '@/components/dropdown';
import { Logo } from '@/components/brand';
import { authFetch } from '../api/authFetch';
import { API_URL } from '../api/config';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { MessageSquare, Plus, Send, Square, Trash2 } from 'lucide-react';
import { type FormEvent, useEffect, useRef, useState } from 'react';
import { Link } from '@/src/router';

import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from '@/components/ui/alert-dialog';
import { Button } from '@/components/ui/button';
import { useCustomizer } from '@/kit/customizer/customizer-provider';

import { readEvents, request, toPatch, type Turn } from '../api/ask';
import { errorMessage } from '../api/errors';
import { AnswerCard } from '../components/AnswerCard';
import { editChart } from '../components/chartEdit';
import { ExportMenu } from '../components/ExportMenu';
import { PANEL } from '../components/Page';
import { useDatasets } from '../hooks/useDatasets';
import { useProviderRegistry } from '../hooks/useProviders';
import { useProviderStore } from '../store/providerStore';

const SUGGESTIONS = ['Summarise this dataset', 'Which category appears most often?', 'Show the trend over time', 'What are the top 10 rows by value?'];

export function ChatPage() {
  const queryClient = useQueryClient();
  // The screen minus the header and page padding (and the breadcrumb row in the top-bar layout).
  const height = useCustomizer((state) => state.layout) === 'top' ? 'h-[calc(100svh-8.75rem)]' : 'h-[calc(100svh-5.5rem)] md:h-[calc(100svh-7.5rem)]';
  const datasets = useDatasets().data?.items ?? [];
  const registry = useProviderRegistry().data;
  const local = useProviderStore((state) => state.items);
  const onServer = registry?.key_storage_mode === 'server';
  const saved = useQuery({
    queryKey: ['provider-configs'],
    enabled: onServer,
    queryFn: async () => (await (await request('providers/configs')).json()) as { items: { id: string; name: string }[] },
  });
  const providers = onServer ? (saved.data?.items ?? []) : local;

  const [chosenDataset, setDataset] = useState(() => new URLSearchParams(window.location.search).get('dataset') ?? '');
  const [chosenProvider, setProvider] = useState('');
  const datasetId = chosenDataset || datasets[0]?.id || '';
  const providerId = chosenProvider || providers[0]?.id || '';
  const [chosenFallback, setFallback] = useState('');
  // Asked only if the first model fails or is unsure.
  const backups = providers.filter((p) => p.id !== providerId);
  const fallbackId = backups.some((p) => p.id === chosenFallback) ? chosenFallback : '';
  const [conversationId, setConversation] = useState<string | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const abort = useRef<AbortController>(null);
  useEffect(() => () => abort.current?.abort(), []);
  const [deleting, setDeleting] = useState<string | null>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const end = useRef<HTMLLIElement>(null);
  const latest = turns.at(-1);
  // Keep the newest answer in view as it streams in.
  useEffect(() => {
    if (latest) end.current?.scrollIntoView({ block: 'end' });
  }, [latest]);

  const history = useQuery({
    queryKey: ['conversations', datasetId],
    enabled: datasetId !== '',
    queryFn: async () => (await (await request(`conversations?dataset_id=${datasetId}`)).json()) as { items: { id: string; title: string }[] },
  });

  const patch = (index: number, change: Partial<Turn>) =>
    setTurns((all) => all.map((turn, i) => (i === index ? { ...turn, ...change } : turn)));

  function reset(id: string | null = null) {
    abort.current?.abort();
    setBusy(false);
    setConversation(id);
    setTurns([]);
  }

  async function open(id: string) {
    reset(id || null);
    if (!id) return;
    const { messages } = await (await request(`conversations/${id}`)).json();
    const loaded: Turn[] = [];
    for (const m of messages) {
      if (m.role === 'user') loaded.push({ question: m.content });
      else if (loaded.length) {
        const meta = m.result_metadata ?? {};
        Object.assign(loaded.at(-1)!, {
          sql: m.sql_query, code: meta.code, python: meta.python, result: meta.result, chart: meta.chart, assumptions: meta.assumptions, usage: meta.usage,
          messageId: meta.error ? undefined : m.id, feedback: m.feedback,
          [meta.error ? 'error' : 'answer']: m.content,
        });
      }
    }
    setTurns(loaded);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const question = text.trim();
    if (!question || busy) return;
    setText('');

    const chart = turns.at(-1)?.chart;
    const edited = chart && editChart(chart, question);
    if (edited) return patch(turns.length - 1, { chart: edited });

    const select = (id: string) => {
      const provider = local.find((p) => p.id === id);
      return onServer
        ? { config_id: id }
        : { provider: provider?.provider, model: provider?.model, api_key: provider?.apiKey, api_base: provider?.baseUrl };
    };
    const index = turns.length;
    const controller = new AbortController();
    abort.current = controller;
    setTurns([...turns, { question, stage: 'planning' }]);
    setBusy(true);
    try {
      const body = { question, provider: select(providerId), fallback: fallbackId ? select(fallbackId) : undefined, conversation_id: conversationId };
      const response = await request(`datasets/${datasetId}/ask`, body, controller.signal);
      await readEvents(response, (name, data) => {
        if (controller.signal.aborted) return;
        if (name === 'conversation') setConversation(data.id);
        else patch(index, toPatch(name, data));
      });
    } catch (error) {
      if (!controller.signal.aborted) patch(index, { error: errorMessage(error), stage: undefined });
    }
    if (controller.signal.aborted) return;
    setBusy(false);
    void queryClient.invalidateQueries({ queryKey: ['conversations'] });
  }

  async function run(index: number, sql: string) {
    try {
      const data = await (await request(`datasets/${datasetId}/query`, { sql })).json();
      patch(index, { ...data, answer: undefined, error: undefined, usage: undefined, messageId: undefined });
    } catch (error) {
      patch(index, { error: errorMessage(error) });
    }
  }

  function stop() {
    abort.current?.abort();
    setBusy(false);
    patch(turns.length - 1, { stage: undefined, warning: 'Stopped before the answer finished.' });
  }

  async function remove(id: string) {
    setDeleting(null);
    await authFetch(new Request(`${API_URL}/api/v1/conversations/${id}`, { method: 'DELETE' }));
    if (id === conversationId) reset();
    void queryClient.invalidateQueries({ queryKey: ['conversations'] });
  }

  const conversations = history.data?.items ?? [];

  return (
    <div className="mx-auto flex w-full max-w-7xl flex-1 gap-6">
      <aside className={`${PANEL} ${height} hidden w-64 shrink-0 flex-col gap-3 p-3 lg:flex`}>
        <Button variant="outline" size="lg" onClick={() => reset()}><Plus /> New conversation</Button>
        {conversations.length > 0 && <h2 className="text-muted-foreground px-2 pt-1 text-xs font-semibold">History</h2>}
        <ul className="min-h-0 flex-1 space-y-0.5 overflow-auto">
          {conversations.map((c) => (
            <li key={c.id} className={`group flex items-center rounded-lg ${c.id === conversationId ? 'bg-accent text-accent-foreground' : 'hover:bg-muted'}`}>
              <button type="button" title={c.title} aria-current={c.id === conversationId ? 'true' : undefined} className="min-w-0 flex-1 truncate px-3 py-2 text-left text-sm" onClick={() => void open(c.id)}>{c.title}</button>
              <button type="button" aria-label={`Delete ${c.title}`} className="text-muted-foreground hover:text-destructive p-2 opacity-0 group-hover:opacity-100 focus-visible:opacity-100 pointer-coarse:opacity-100" onClick={() => setDeleting(c.id)}><Trash2 className="size-4" /></button>
            </li>
          ))}
        </ul>
        {conversations.length === 0 && <p className="text-muted-foreground flex items-center gap-2 px-2 pb-1 text-sm"><MessageSquare className="size-4 shrink-0" />Saved conversations appear here.</p>}
      </aside>

      <section className={`${height} flex min-w-0 flex-1 flex-col`}>
        <h1 className="sr-only">Chat</h1>
        <div className="mb-4 flex gap-2 lg:hidden">
          <Dropdown label="Conversation" className="flex-1" value={conversationId ?? ''} onChange={(id) => void open(id)} options={[{ value: '', label: 'New conversation' }, ...conversations.map((c) => ({ value: c.id, label: c.title }))]} />
          {conversationId && <Button variant="outline" size="icon" className="size-10" aria-label="Delete this conversation" onClick={() => setDeleting(conversationId)}><Trash2 /></Button>}
        </div>
        {conversationId && turns.length > 0 && !busy && (
          <div className="mx-auto mb-3 flex w-full max-w-3xl justify-end px-1">
            <ExportMenu items={[
              { label: 'Jupyter notebook (.ipynb)', path: `conversations/${conversationId}/export?format=ipynb`, fallback: 'analysis.ipynb' },
              { label: 'Python script (.py)', path: `conversations/${conversationId}/export?format=py`, fallback: 'analysis.py' },
              { label: 'Report (.html)', path: `conversations/${conversationId}/export?format=html`, fallback: 'report.html' },
              { label: 'Print or save as PDF', path: `conversations/${conversationId}/export?format=html` },
              { label: 'Dataset (.parquet)', path: `datasets/${datasetId}/download`, fallback: 'dataset.parquet' },
            ]} />
          </div>
        )}
        {/* Messages scroll here, above the input, so nothing ever passes behind it. */}
        <div className="min-h-0 flex-1 overflow-y-auto">
          <div className="mx-auto h-full w-full max-w-3xl px-1">
          {turns.length === 0 ? (
            <div className="flex min-h-full flex-col items-center justify-center gap-4 py-6 text-center">
              <Logo className="text-primary w-20" />
              <h2 className="text-2xl font-bold sm:text-3xl">What do you want to know?</h2>
              {datasets.length === 0 && <Link to="/datasets" className="text-primary font-medium underline underline-offset-4">Upload a dataset first</Link>}
              {providers.length === 0 && <Link to="/settings" className="text-primary font-medium underline underline-offset-4">Add a model provider</Link>}
              <div className="mt-2 flex flex-wrap justify-center gap-2">
                {SUGGESTIONS.map((s) => <button key={s} type="button" className="bg-card hover:border-primary hover:bg-accent/50 rounded-full border px-4 py-2 text-sm" onClick={() => { setText(s); input.current?.focus(); }}>{s}</button>)}
              </div>
            </div>
          ) : (
            <ul className="space-y-8 pb-4">{turns.map((turn, i) => <AnswerCard key={i} turn={turn} datasetId={datasetId} conversationId={conversationId} onRun={(sql) => void run(i, sql)} />)}<li ref={end} aria-hidden="true" /></ul>
          )}
          </div>
        </div>

        <form className="mx-auto w-full max-w-3xl shrink-0 px-1 pt-3" onSubmit={submit}>
          <div className="bg-card focus-within:border-primary focus-within:ring-ring/20 rounded-2xl border p-3 shadow-(--surface-shadow) focus-within:ring-3">
            <textarea ref={input} aria-label="Question" rows={2} maxLength={2000} value={text} placeholder="Ask about your data" className="field-sizing-content max-h-40 min-h-12 w-full resize-none bg-transparent px-1 text-base outline-none"
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); e.currentTarget.form!.requestSubmit(); } }} />
            <div className="flex flex-wrap items-center gap-2">
              <Dropdown up label="Dataset" placeholder="No dataset" className="min-w-0 flex-1 sm:w-48 sm:flex-none" value={datasetId} onChange={(id) => { setDataset(id); reset(); }} options={datasets.map((d) => ({ value: d.id, label: d.name, hint: `${d.row_count.toLocaleString()} rows` }))} />
              <Dropdown up label="Model" placeholder="No model" className="min-w-0 flex-1 sm:w-44 sm:flex-none" value={providerId} onChange={setProvider} options={providers.map((p) => ({ value: p.id, label: p.name }))} />
              {backups.length > 0 && <Dropdown up label="Backup model" className="min-w-0 flex-1 sm:w-44 sm:flex-none" value={fallbackId} onChange={setFallback} options={[{ value: '', label: 'No backup model' }, ...backups.map((p) => ({ value: p.id, label: p.name }))]} />}
              {busy
                ? <Button type="button" variant="outline" size="lg" className="ms-auto" onClick={stop}><Square /> Stop</Button>
                : <Button type="submit" size="lg" className="ms-auto" disabled={!datasetId || !providerId || !text.trim()}><Send /> Ask</Button>}
            </div>
          </div>
          <p className="text-muted-foreground mt-2 text-center text-xs">Your question, column details and result rows are sent to your model provider.</p>
        </form>
      </section>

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