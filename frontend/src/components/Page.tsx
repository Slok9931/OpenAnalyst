'use client';
import { CircleAlert } from 'lucide-react';
import { type ReactNode, useEffect } from 'react';

import { Alert, AlertDescription } from '@/components/ui/alert';

/** The one surface every screen is built from. */
export const PANEL = 'bg-card rounded-xl border shadow-(--surface-shadow)';

/** Names the browser tab, which is also what a screen reader says when a page opens. */
export function usePageTitle(title: string) {
  useEffect(() => {
    document.title = `${title} | OpenAnalyst`;
    return () => { document.title = 'OpenAnalyst'; };
  }, [title]);
}

export function Page(props: { title: string; description?: ReactNode; actions?: ReactNode; children: ReactNode }) {
  usePageTitle(props.title);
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
  return (
    <Alert variant="destructive">
      <CircleAlert />
      <AlertDescription>{message}</AlertDescription>
    </Alert>
  );
}
