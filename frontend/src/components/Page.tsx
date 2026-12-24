'use client';
import { useQueryClient } from '@tanstack/react-query';
import { CircleAlert } from 'lucide-react';
import { type ReactNode, useEffect } from 'react';

import { Alert, AlertDescription } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';

import { UNREACHABLE } from '../api/errors';

/** The one surface every screen is built from. */
export const PANEL = 'bg-card rounded-xl border shadow-(--surface-shadow)';

/** Names the browser tab after a dataset or dashboard. Other pages have a fixed `metadata.title`. */
export function usePageTitle(title: string | undefined) {
  useEffect(() => { if (title) document.title = `${title} | OpenAnalyst`; }, [title]);
}

export function Page(props: { title: string; description?: ReactNode; actions?: ReactNode; children: ReactNode }) {
  return (
    <section className="mx-auto w-full max-w-6xl space-y-6 py-2">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div className="min-w-0 space-y-1">
          <h1 className="text-2xl font-bold wrap-break-word sm:text-3xl">{props.title}</h1>
          {props.description && <p className="text-muted-foreground text-sm">{props.description}</p>}
        </div>
        {props.actions && <div className="flex flex-wrap items-center gap-2">{props.actions}</div>}
      </header>
      {props.children}
    </section>
  );
}

/** Related figures in one panel, divided by hairlines. */
export function Stats({ items }: { items: [label: string, value: string][] }) {
  return (
    <dl className={`${PANEL} grid divide-y sm:auto-cols-fr sm:grid-flow-col sm:divide-x sm:divide-y-0`}>
      {items.map(([label, value]) => (
        <div key={label} className="px-5 py-4">
          <dt className="text-muted-foreground text-sm">{label}</dt>
          <dd className="mt-1 text-2xl font-bold tabular-nums">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function ErrorAlert({ message }: { message: string }) {
  const queryClient = useQueryClient();
  // What this page failed to load. A failed action, such as saving, has its own button.
  const failed = { type: 'active', predicate: (query: { state: { status: string } }) => query.state.status === 'error' } as const;
  const canRetry = message === UNREACHABLE && queryClient.getQueryCache().findAll(failed).length > 0;
  return (
    <Alert variant="destructive">
      <CircleAlert />
      <AlertDescription>
        {message}
        {canRetry && <Button variant="outline" size="sm" className="text-foreground mt-2 block" onClick={() => void queryClient.refetchQueries(failed)}>Try again</Button>}
      </AlertDescription>
    </Alert>
  );
}
