import { useQuery, useQueryClient } from '@tanstack/react-query';
import { MessageSquare, Plus, Send } from 'lucide-react';
import { type FormEvent, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router';

import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';

import { readEvents, request, toPatch, type Turn } from '../api/ask';
import { errorMessage } from '../api/errors';
import { AnswerCard } from '../components/AnswerCard';
import { editChart } from '../components/chartEdit';
import { Page } from '../components/Page';
import { useDatasets } from '../hooks/useDatasets';
import { useProviderRegistry } from '../hooks/useProviders';
import { useProviderStore } from '../store/providerStore';

const SELECT = 'bg-card border-input h-9 max-w-full rounded-md border px-2 text-sm';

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

  const [chosenDataset, setDataset] = useState('');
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

  return (
    <Page title="Chat" description="Your question, column details and result rows are sent to your model provider.">
      <div className="flex flex-wrap gap-2">
        <select aria-label="Dataset" className={SELECT} value={datasetId} onChange={(e) => { setDataset(e.target.value); reset(); }}>
          {datasets.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
        </select>
        <select aria-label="Model" className={SELECT} value={providerId} onChange={(e) => setProvider(e.target.value)}>
          {providers.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
        <select aria-label="Conversation" className={SELECT} value={conversationId ?? ''} onChange={(e) => void open(e.target.value)}>
          <option value="">New conversation</option>
          {history.data?.items?.map((c) => <option key={c.id} value={c.id}>{c.title}</option>)}
        </select>
        <Button variant="outline" onClick={() => reset()}><Plus /> New</Button>
      </div>

      {turns.length === 0 && (
        <div className="text-muted-foreground flex flex-col items-center gap-3 py-10 text-center">
          <MessageSquare className="size-8" />
          <p>Ask a question about your data.</p>
          {datasets.length === 0 && <Link to="/datasets" className="underline">Upload a dataset first</Link>}
          {providers.length === 0 && <Link to="/settings" className="underline">Add a model provider</Link>}
        </div>
      )}
      <ul className="space-y-6">
        {turns.map((turn, i) => <AnswerCard key={i} turn={turn} onRun={(sql) => void run(i, sql)} />)}
      </ul>

      <form className="bg-background sticky bottom-0 flex gap-2 py-3" onSubmit={submit}>
        <Input aria-label="Question" className="bg-card h-10" placeholder="For example: total sales by region" maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} />
        <Button type="submit" size="lg" disabled={busy || !datasetId || !providerId}><Send /> Ask</Button>
      </form>
    </Page>
  );
}
