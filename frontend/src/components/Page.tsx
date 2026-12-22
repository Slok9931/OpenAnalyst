import { CircleAlert } from 'lucide-react';
import type { ReactNode } from 'react';

import { Alert, AlertDescription } from '@/components/ui/alert';

export function Page(props: { title: string; description?: string; children: ReactNode }) {
  return (
    <section className="mx-auto max-w-6xl space-y-6">
      <header className="space-y-1 border-b pb-4">
        <h1 className="text-2xl font-semibold tracking-tight break-words">{props.title}</h1>
        {props.description && (
          <p className="text-muted-foreground text-sm">{props.description}</p>
        )}
      </header>
      {props.children}
    </section>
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
