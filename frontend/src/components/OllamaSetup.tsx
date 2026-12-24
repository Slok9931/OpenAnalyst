'use client';
import { useQuery } from '@tanstack/react-query';
import { Check, Copy, ExternalLink, RefreshCw } from 'lucide-react';
import { type ReactNode, useState } from 'react';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Link } from '@/src/router';

import { api } from '../api/client';
import { errorMessage } from '../api/errors';
import { useConnectionTest, useSavedProviders, useSaveProvider } from '../hooks/useProviders';
import { ErrorAlert, PANEL } from './Page';
import { TestStatus } from './TestStatus';

function Step({ number, title, done, children }: { number: number; title: string; done: boolean; children: ReactNode }) {
  return (
    <li className="flex gap-4 p-5">
      <span className={`grid size-7 shrink-0 place-items-center rounded-full text-sm font-semibold ${done ? 'bg-primary text-primary-foreground' : 'bg-muted'}`}>
        {done ? <Check className="size-4" aria-label="Done" /> : number}
      </span>
      <div className="min-w-0 flex-1 space-y-3 text-sm">
        <h3 className="pt-0.5 text-base font-semibold">{title}</h3>
        {children}
      </div>
    </li>
  );
}

function Command({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="bg-muted flex w-fit max-w-full items-center gap-2 rounded-lg py-1 ps-3 pe-1">
      <code className="overflow-x-auto whitespace-nowrap">{text}</code>
      <Button variant="ghost" size="icon-sm" aria-label={copied ? 'Copied' : `Copy ${text}`} onClick={() => void navigator.clipboard.writeText(text).then(() => setCopied(true))}>{copied ? <Check /> : <Copy />}</Button>
    </div>
  );
}

/** Install Ollama, check it, download a model, save it. */
export function OllamaSetup() {
  const [address, setAddress] = useState('');
  const [checked, setChecked] = useState('');
  const [picked, setPicked] = useState('');
  const status = useQuery({
    queryKey: ['ollama', checked],
    // Notice by itself when Ollama starts or a download finishes.
    refetchInterval: 5000,
    queryFn: async ({ signal }) =>
      (await api.GET('/api/v1/providers/ollama/status', { params: { query: { api_base: checked || undefined } }, signal })).data!,
  });
  const { providers } = useSavedProviders();
  const save = useSaveProvider();
  const test = useConnectionTest();

  const { reachable = false, installed = [], recommended = [] } = status.data ?? {};
  const others = installed.filter((m) => !recommended.some((r) => r.name === m.name));
  const model = picked || recommended.find((m) => m.installed)?.name || recommended.find((m) => m.suggested)?.name || '';
  const ready = reachable && installed.some((m) => m.name === model);
  const saved = providers.some((p) => p.model === model);

  async function finish() {
    const result = await test.mutateAsync({ provider: 'ollama', model, api_base: checked || null });
    if (result.ok && !saved) save.mutate({ provider: 'ollama', model, name: `Local ${model}`, apiKey: null, baseUrl: checked || null });
  }

  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-lg font-semibold">Run a model on your own computer</h2>
        <p className="text-muted-foreground text-sm">Nothing you ask or upload leaves the machine, and there is no bill. Answers are slower and less accurate than with a large hosted model.</p>
      </div>
      {status.isError && <ErrorAlert message={errorMessage(status.error)} />}
      <ol className={`${PANEL} divide-y`}>
        <Step number={1} title="Install and start Ollama" done={reachable}>
          <p className="text-muted-foreground">Ollama is a free program that runs models. Install it on the machine the OpenAnalyst backend runs on, then open it.</p>
          <a href="https://ollama.com/download" target="_blank" rel="noreferrer" className="text-primary inline-flex items-center gap-1 font-medium underline underline-offset-4">Download Ollama <ExternalLink className="size-3.5" /></a>
        </Step>
        <Step number={2} title="Check that it answers" done={reachable}>
          <p role="status">{status.isPending ? 'Checking…' : reachable ? `Ollama is running, with ${installed.length} ${installed.length === 1 ? 'model' : 'models'} installed.` : 'Ollama does not answer yet. This page keeps checking.'}</p>
          <details open={checked !== ''}>
            <summary className="text-muted-foreground w-fit cursor-pointer">Ollama is at another address</summary>
            <form className="mt-2 flex flex-wrap gap-2" onSubmit={(event) => { event.preventDefault(); setChecked(address.trim()); }}>
              <Input type="url" aria-label="Ollama address" className="w-full sm:w-80" placeholder="http://localhost:11434" value={address} onChange={(event) => setAddress(event.target.value)} />
              <Button type="submit" variant="outline"><RefreshCw /> Check</Button>
            </form>
            <p className="text-muted-foreground mt-2">If the backend runs in Docker, try http://host.docker.internal:11434.</p>
          </details>
        </Step>
        <Step number={3} title="Download a model" done={ready}>
          <fieldset className="divide-y rounded-lg border">
            <legend className="sr-only">Model</legend>
            {recommended.map((m) => (
              <label key={m.name} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2.5">
                <input type="radio" name="local-model" className="accent-primary" checked={model === m.name} onChange={() => { setPicked(m.name); test.reset(); save.reset(); }} />
                <span className="font-medium">{m.name}</span>
                {m.suggested && <Badge variant="secondary">Suggested for this machine</Badge>}
                {m.installed && <Badge variant="outline">Installed</Badge>}
                <span className="text-muted-foreground ms-auto">{m.download_gb} GB download, needs {m.memory_gb} GB memory, {m.accuracy_pct}% right in our tests</span>
              </label>
            ))}
            {others.map((m) => (
              <label key={m.name} className="flex items-center gap-3 px-3 py-2.5">
                <input type="radio" name="local-model" className="accent-primary" checked={model === m.name} onChange={() => { setPicked(m.name); test.reset(); save.reset(); }} />
                <span className="font-medium">{m.name}</span>
                <Badge variant="outline">Installed</Badge>
              </label>
            ))}
          </fieldset>
          {!ready && model && (
            <>
              <p>Run this in a terminal and wait until it is done:</p>
              <Command text={`ollama pull ${model}`} />
            </>
          )}
        </Step>
        <Step number={4} title="Test and save it" done={saved && ready}>
          <p className="text-muted-foreground">The first answer can take a minute, because the model has to load.</p>
          <Button disabled={!ready || test.isPending || save.isPending} onClick={() => void finish().catch(() => undefined)}>{saved ? 'Test again' : 'Test and save'}</Button>
          <TestStatus test={test} />
          {save.isError && <ErrorAlert message={errorMessage(save.error)} />}
          {saved && ready && <p>Saved. <Link to="/home" className="text-primary font-medium underline underline-offset-4">Ask your first question</Link></p>}
        </Step>
      </ol>
    </div>
  );
}
