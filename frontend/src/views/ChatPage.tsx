'use client';
import { Dropdown } from '@/components/dropdown';
import { Logo } from '@/components/brand';
import { authFetch } from '../api/authFetch';
import { API_URL } from '../api/config';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Plus, Send, Trash2 } from 'lucide-react';
import { type FormEvent, useEffect, useRef, useState } from 'react';
import { Link } from '@/src/router';

import { Button } from '@/components/ui/button';

import { readEvents, request, toPatch, type Turn } from '../api/ask';
import { errorMessage } from '../api/errors';
import { AnswerCard } from '../components/AnswerCard';
import { editChart } from '../components/chartEdit';
import { useDatasets } from '../hooks/useDatasets';
import { useProviderRegistry } from '../hooks/useProviders';
import { useProviderStore } from '../store/providerStore';

const SUGGESTIONS = ['Summarise this dataset', 'Which category appears most often?', 'Show the trend over time', 'What are the top 10 rows by value?'];

export function ChatPage() {
  const queryClient = useQueryClient();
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
  const [conversationId, setConversation] = useState<string | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const abort = useRef<AbortController>(null);
  useEffect(() => () => abort.current?.abort(), []);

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
          sql: m.sql_query, code: meta.code, python: meta.python, result: meta.result, chart: meta.chart, usage: meta.usage,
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

    const provider = local.find((p) => p.id === providerId);
    const selection = onServer
      ? { config_id: providerId }
      : { provider: provider?.provider, model: provider?.model, api_key: provider?.apiKey, api_base: provider?.baseUrl };
    const index = turns.length;
    const controller = new AbortController();
    abort.current = controller;
    setTurns([...turns, { question, stage: 'planning' }]);
    setBusy(true);
    try {
      const body = { question, provider: selection, conversation_id: conversationId };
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
      patch(index, { ...data, answer: undefined, error: undefined, usage: undefined });
    } catch (error) {
      patch(index, { error: errorMessage(error) });
    }
  }

  async function remove(id: string) {
    if (!window.confirm('Delete this conversation?')) return;
    await authFetch(new Request(`${API_URL}/api/v1/conversations/${id}`, { method: 'DELETE' }));
    if (id === conversationId) reset();
    void queryClient.invalidateQueries({ queryKey: ['conversations'] });
  }

  const conversations = history.data?.items ?? [];

  return (
    <div className="mx-auto flex w-full max-w-7xl flex-1 gap-6">
      <aside className="bg-card sticky top-20 hidden h-[calc(100svh-7rem)] w-64 shrink-0 flex-col gap-3 rounded-2xl border p-3 lg:flex">
        <Button size="lg" onClick={() => reset()}><Plus /> New conversation</Button>
        <ul className="min-h-0 flex-1 space-y-1 overflow-auto">
          {conversations.map((c) => (
            <li key={c.id} className={`group flex items-center rounded-lg ${c.id === conversationId ? 'bg-accent text-accent-foreground' : 'hover:bg-muted'}`}>
              <button type="button" className="min-w-0 flex-1 truncate px-3 py-2 text-left text-sm" onClick={() => void open(c.id)}>{c.title}</button>
              <button type="button" aria-label={`Delete ${c.title}`} className="p-2 opacity-0 group-hover:opacity-100 focus-visible:opacity-100" onClick={() => void remove(c.id)}><Trash2 className="size-4" /></button>
            </li>
          ))}
        </ul>
        {conversations.length === 0 && <p className="text-muted-foreground px-2 pb-2 text-sm">Saved conversations appear here.</p>}
      </aside>

      <section className="flex min-h-[calc(100svh-7rem)] min-w-0 flex-1 flex-col">
        <h1 className="sr-only">Chat</h1>
        <Dropdown label="Conversation" className="mb-4 lg:hidden" value={conversationId ?? ''} onChange={(id) => void open(id)} options={[{ value: '', label: 'New conversation' }, ...conversations.map((c) => ({ value: c.id, label: c.title }))]} />
        <div className="mx-auto w-full max-w-3xl flex-1">
          {turns.length === 0 ? (
            <div className="flex h-full flex-col items-center justify-center gap-4 py-12 text-center">
              <Logo className="text-primary w-24" />
              <h2 className="text-3xl font-bold tracking-tight">What do you want to know?</h2>
              {datasets.length === 0 && <Link to="/datasets" className="underline">Upload a dataset first</Link>}
              {providers.length === 0 && <Link to="/settings" className="underline">Add a model provider</Link>}
              <div className="mt-2 grid w-full gap-3 sm:grid-cols-2">
                {SUGGESTIONS.map((s) => <button key={s} type="button" className="bg-card hover:border-primary rounded-xl border p-4 text-left text-sm" onClick={() => setText(s)}>{s}</button>)}
              </div>
            </div>
          ) : (
            <ul className="space-y-8 pb-6">{turns.map((turn, i) => <AnswerCard key={i} turn={turn} onRun={(sql) => void run(i, sql)} />)}</ul>
          )}
        </div>

        <form className="bg-background sticky bottom-0 mx-auto w-full max-w-3xl pt-2 pb-3" onSubmit={submit}>
          <div className="bg-card focus-within:border-primary rounded-2xl border p-3 shadow-lg">
            <textarea aria-label="Question" rows={2} maxLength={2000} value={text} placeholder="Ask about your data" className="w-full resize-none bg-transparent px-1 text-base outline-none"
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); e.currentTarget.form!.requestSubmit(); } }} />
            <div className="flex flex-wrap items-center gap-2">
              <Dropdown up label="Dataset" placeholder="No dataset" className="w-44" value={datasetId} onChange={(id) => { setDataset(id); reset(); }} options={datasets.map((d) => ({ value: d.id, label: d.name, hint: `${d.row_count.toLocaleString()} rows` }))} />
              <Dropdown up label="Model" placeholder="No model" className="w-44" value={providerId} onChange={setProvider} options={providers.map((p) => ({ value: p.id, label: p.name }))} />
              <Button type="submit" size="lg" className="ms-auto" disabled={busy || !datasetId || !providerId || !text.trim()}><Send /> Ask</Button>
            </div>
          </div>
          <p className="text-muted-foreground mt-2 text-center text-xs">Your question, column details and result rows are sent to your model provider.</p>
        </form>
      </section>
    </div>
  );
}
