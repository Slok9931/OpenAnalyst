'use client';
import { useEffect } from 'react';

import { Button, buttonVariants } from '@/components/ui/button';

import { reportError } from '../api/report';

export function PageCrash({ error, reset }: { error: Error; reset: () => void }) {
  useEffect(() => reportError(error), [error]);
  return (
    <section role="alert" className="mx-auto w-full max-w-xl space-y-4 py-16 text-center">
      <h1 className="text-2xl font-bold">This page stopped working</h1>
      <p className="text-muted-foreground">Your data is safe. Try again, and if it happens every time, go back home.</p>
      <div className="flex justify-center gap-2">
        <Button size="lg" onClick={reset}>Try again</Button>
        {/* A full load, because the app itself may be what broke. */}
        <a href="/home" className={buttonVariants({ variant: 'outline', size: 'lg' })}>Back to home</a>
      </div>
    </section>
  );
}
