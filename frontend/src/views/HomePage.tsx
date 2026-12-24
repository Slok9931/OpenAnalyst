'use client';
import { Check, Database, FileSpreadsheet, KeyRound, MessagesSquare } from 'lucide-react';
import { useRouter } from 'next/navigation';
import { type ReactNode, useState } from 'react';

import { Dropdown } from '@/components/dropdown';
import { Skeleton } from '@/components/ui/skeleton';
import { Link } from '@/src/router';

import { errorMessage } from '../api/errors';
import { ago } from '../components/ago';
import { Composer, ModelPicker, useChosenModels } from '../components/Composer';
import { DashboardCard } from '../components/DashboardCard';
import { ErrorAlert, PANEL, usePageTitle } from '../components/Page';
import { useConversations } from '../hooks/useConversations';
import { useDashboards } from '../hooks/useDashboards';
import { useDatasets } from '../hooks/useDatasets';
import { useAskStore } from '../store/askStore';

function Section({ title, to, children }: { title: string; to?: string; children: ReactNode }) {
  return (
    <section className="min-w-0 space-y-3">
      <div className="flex items-baseline justify-between gap-3">
        <h2 className="font-semibold">{title}</h2>
        {to && <Link to={to} className="text-muted-foreground hover:text-foreground text-sm underline-offset-4 hover:underline">See all</Link>}
      </div>
      {children}
    </section>
  );
}

const ROW = 'hover:bg-muted/60 relative flex items-center gap-3 px-4 py-3';
const ROW_LINK = 'block truncate text-sm font-medium outline-none after:absolute after:inset-0 focus-visible:underline focus-visible:after:ring-2 focus-visible:after:ring-ring focus-visible:after:ring-inset';

export function HomePage() {
  usePageTitle('Home');
  const router = useRouter();
  const datasets = useDatasets();
  const conversations = useConversations(undefined, 20);
  const dashboards = useDashboards();
  const { providers, providerId } = useChosenModels();
  const [text, setText] = useState('');
  const [chosen, setChosen] = useState('');

  const items = datasets.data?.items ?? [];
  const names = new Map(items.map((d) => [d.id, d.name]));
  // Conversations outlive their dataset, but cannot be continued without it.
  const recent = (conversations.data ?? []).filter((c) => c.dataset_id && names.has(c.dataset_id));
  const datasetId = chosen || recent[0]?.dataset_id || items[0]?.id || '';
  const error = datasets.error ?? conversations.error ?? dashboards.error;

  function ask() {
    useAskStore.setState({ pending: { datasetId, question: text.trim() } });
    router.push(`/datasets/${datasetId}`);
  }

  const steps = [
    { done: items.length > 0, Icon: Database, title: 'Add a dataset', text: 'Upload a file, or import a Google Sheet or a database table.', to: '/datasets' },
    { done: providers.length > 0, Icon: KeyRound, title: 'Connect a model', text: 'Use your own key, or a local model that costs nothing.', to: '/settings?tab=providers' },
    { done: recent.length > 0, Icon: MessagesSquare, title: 'Ask your first question', text: 'Every answer comes with its chart, its rows and its SQL.', to: items[0] ? `/datasets/${items[0].id}` : '/datasets' },
  ];
  const ready = steps[0].done && steps[1].done;

  if (datasets.isPending || conversations.isPending) return <Skeleton role="status" aria-label="Loading" className="mx-auto h-64 w-full max-w-5xl" />;

  return (
    <div className="mx-auto w-full max-w-5xl space-y-10 pt-6 pb-4 sm:pt-12">
      <div className="space-y-5">
        <h1 className="text-3xl font-bold sm:text-4xl">What do you want to know?</h1>
        {error && <ErrorAlert message={errorMessage(error)} />}
        {ready && (
          <Composer value={text} onChange={setText} onSubmit={ask} disabled={!datasetId || !providerId} placeholder={`Ask about ${names.get(datasetId) ?? 'your data'}`}>
            <Dropdown quiet label="Dataset" className="max-w-56" value={datasetId} onChange={setChosen} options={items.map((d) => ({ value: d.id, label: d.name, hint: `${d.row_count.toLocaleString()} rows` }))} />
            <ModelPicker />
          </Composer>
        )}
        {!(ready && steps[2].done) && (
          <ol className={`${PANEL} grid overflow-hidden max-md:divide-y md:grid-cols-3 md:divide-x`}>
            {steps.map(({ done, Icon, title, text: detail, to }) => (
              <li key={title} className="hover:bg-muted/60 relative space-y-1 p-5">
                {done ? <Check aria-label="Done" className="text-success size-5" /> : <Icon className="text-primary size-5" />}
                <Link to={to} className={`block pt-2 font-semibold outline-none after:absolute after:inset-0 focus-visible:underline focus-visible:after:ring-2 focus-visible:after:ring-ring focus-visible:after:ring-inset ${done ? 'text-muted-foreground' : ''}`}>{title}</Link>
                <p className="text-muted-foreground text-sm">{detail}</p>
              </li>
            ))}
          </ol>
        )}
      </div>

      {items.length > 0 && (
        <div className="grid gap-8 lg:grid-cols-[1.4fr_1fr]">
          <Section title="Recent conversations">
            {recent.length === 0 && <p className="text-muted-foreground text-sm">Questions you ask are kept here, so you can pick them up again.</p>}
            {recent.length > 0 && (
              <ul className={`${PANEL} divide-y overflow-hidden`}>
                {recent.slice(0, 6).map((c) => (
                  <li key={c.id} className={ROW}>
                    <div className="min-w-0 flex-1">
                      <Link to={`/datasets/${c.dataset_id}?c=${c.id}`} className={ROW_LINK}>{c.title}</Link>
                      <p className="text-muted-foreground truncate text-xs">{names.get(c.dataset_id!)}</p>
                    </div>
                    <span className="text-muted-foreground shrink-0 text-xs">{ago(c.updated_at)}</span>
                  </li>
                ))}
              </ul>
            )}
          </Section>
          <Section title="Datasets" to="/datasets">
            <ul className={`${PANEL} divide-y overflow-hidden`}>
              {items.slice(0, 6).map((d) => (
                <li key={d.id} className={ROW}>
                  <FileSpreadsheet className="text-primary size-4 shrink-0" />
                  <div className="min-w-0 flex-1">
                    <Link to={`/datasets/${d.id}`} className={ROW_LINK}>{d.name}</Link>
                    <p className="text-muted-foreground text-xs tabular-nums">{d.row_count.toLocaleString()} rows, {d.column_count} columns</p>
                  </div>
                </li>
              ))}
            </ul>
          </Section>
        </div>
      )}
      {dashboards.data && dashboards.data.length > 0 && (
        <Section title="Dashboards" to="/dashboards">
          <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">{dashboards.data.slice(0, 3).map((d) => <DashboardCard key={d.id} dashboard={d} />)}</ul>
        </Section>
      )}
    </div>
  );
}
