'use client';
import { useMutation } from '@tanstack/react-query';
import { ThumbsDown, ThumbsUp } from 'lucide-react';
import { type FormEvent, useId, useState } from 'react';

import { Button } from '@/components/ui/button';

import { api, type Schemas } from '../api/client';
import { errorMessage } from '../api/errors';

type Feedback = Schemas['FeedbackItem'];
interface Props {
  conversationId: string;
  messageId: string;
  sql?: string | null;
  /** Whether the query reads several datasets. Such a query cannot be an example yet. */
  joined?: boolean;
  initial?: Feedback | null;
}

/** Rate an answer. Sharing it as an example is a separate, unticked choice. */
export function FeedbackBar({ conversationId, messageId, sql, joined, initial = null }: Props) {
  const id = useId();
  const [saved, setSaved] = useState<Feedback | null>(initial);
  const [open, setOpen] = useState<'up' | 'down' | null>(null);
  const [correction, setCorrection] = useState('');
  const [consent, setConsent] = useState(false);
  const params = { path: { conversation_id: conversationId, message_id: messageId } };
  const url = '/api/v1/conversations/{conversation_id}/messages/{message_id}/feedback' as const;

  const save = useMutation({
    mutationFn: async (body: Schemas['FeedbackRequest']) => (await api.PUT(url, { params, body })).data!,
    onSuccess: setSaved,
  });
  const withdraw = useMutation({
    mutationFn: () => api.DELETE(url, { params }),
    onSuccess: () => { setSaved(null); setOpen(null); },
  });

  function rate(rating: 'up' | 'down') {
    if (saved?.rating === rating) return withdraw.mutate();
    setCorrection(rating === 'down' ? (sql ?? '') : '');
    setConsent(false);
    setOpen(rating);
    save.mutate({ rating, use_as_example: false });
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    const changed = open === 'down' && correction.trim() !== (sql ?? '').trim();
    save.mutate(
      { rating: open!, correction: changed ? correction : null, use_as_example: consent },
      { onSuccess: () => setOpen(null) },
    );
  }

  const busy = save.isPending || withdraw.isPending;
  const error = save.error ?? withdraw.error;
  const edited = correction.trim() !== '' && correction.trim() !== (sql ?? '').trim();
  return (
    <>
      <div className="flex flex-wrap items-center">
        <Button variant="ghost" size="icon-sm" aria-label="Good answer" aria-pressed={saved?.rating === 'up'} disabled={busy} className="aria-pressed:text-primary" onClick={() => rate('up')}><ThumbsUp /></Button>
        <Button variant="ghost" size="icon-sm" aria-label="Bad answer" aria-pressed={saved?.rating === 'down'} disabled={busy} className="aria-pressed:text-destructive" onClick={() => rate('down')}><ThumbsDown /></Button>
        {saved?.use_as_example && !open && <span className="text-muted-foreground ms-1 text-xs">Used as an example for your similar questions. Press the thumb again to remove it.</span>}
      </div>
      {open && sql && !(joined && open === 'up') && (
        <form onSubmit={submit} className="bg-muted/50 order-last w-full space-y-3 rounded-lg border p-3">
          {open === 'down' && (
            <div className="space-y-1.5">
              <label htmlFor={`${id}-sql`} className="text-sm font-medium">What should the query have been? (optional)</label>
              <textarea id={`${id}-sql`} rows={4} value={correction} onChange={(event) => setCorrection(event.target.value)} className="bg-card focus-visible:ring-ring/50 w-full resize-y rounded-lg border p-3 font-mono text-sm outline-none focus-visible:ring-3" />
            </div>
          )}
          {!joined && <label className="flex items-start gap-2 text-sm">
            <input type="checkbox" className="accent-primary mt-0.5 size-4" checked={consent} disabled={open === 'down' && !edited} onChange={(event) => setConsent(event.target.checked)} />
            <span>Use this query as an example when I ask similar questions. It is sent to my model provider with them, and never used for other people.</span>
          </label>}
          <div className="flex gap-2">
            <Button type="submit" size="sm" disabled={busy}>Save</Button>
            <Button type="button" variant="ghost" size="sm" onClick={() => setOpen(null)}>Close</Button>
          </div>
        </form>
      )}
      {error && <p role="alert" className="text-destructive order-last w-full text-sm">{errorMessage(error)}</p>}
    </>
  );
}
