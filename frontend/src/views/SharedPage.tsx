'use client';
import { useQuery } from '@tanstack/react-query';
import { useEffect, useState } from 'react';

import { Logo } from '@/components/brand';
import { Skeleton } from '@/components/ui/skeleton';

import type { Chart } from '../api/ask';
import { api } from '../api/client';
import { errorMessage } from '../api/errors';
import { ChartBody } from '../components/ChartBody';
import { ErrorAlert, Page, PANEL } from '../components/Page';
import { RichText } from '../components/RichText';

/** A dashboard for anyone with the link. The token is after the #, which browsers do not send. */
export function SharedPage() {
  const [token, setToken] = useState(() => window.location.hash.slice(1));
  useEffect(() => {
    const read = () => setToken(window.location.hash.slice(1));
    window.addEventListener('hashchange', read);
    return () => window.removeEventListener('hashchange', read);
  }, []);
  const shared = useQuery({
    queryKey: ['shared', token],
    retry: false,
    queryFn: async ({ signal }) => (await api.GET('/api/v1/shared', { params: { header: { 'X-Share-Token': token } }, signal })).data!,
  });

  return (
    <main className="min-h-dvh p-4 sm:p-8">
      <p className="text-muted-foreground mx-auto mb-6 flex w-full max-w-6xl items-center gap-2 text-sm font-semibold"><Logo className="text-primary w-9" />OpenAnalyst</p>
      {shared.isPending && <Skeleton role="status" aria-label="Loading dashboard" className="mx-auto h-64 max-w-6xl" />}
      {shared.isError && <div className="mx-auto max-w-xl"><ErrorAlert message={errorMessage(shared.error)} /></div>}
      {shared.data && (
        <Page title={shared.data.name} description={`Read-only. This link works until ${new Date(shared.data.expires_at).toLocaleString()}.`}>
          {shared.data.items.length === 0 && <p className={`${PANEL} text-muted-foreground p-8 text-center text-sm`}>This dashboard is empty.</p>}
          <ul className="grid gap-4 lg:grid-cols-2">
            {shared.data.items.map((item, index) => (
              <li key={index} className={`${PANEL} flex min-w-0 flex-col gap-3 p-4 ${item.width === 2 ? 'lg:col-span-2' : ''}`}>
                <h2 className="font-semibold wrap-break-word">{item.title}</h2>
                <ChartBody chart={item.chart as Chart} result={item.result} label={`Chart: ${item.title}`} />
                {item.note && <RichText text={item.note} className="text-muted-foreground text-sm" />}
                <p className="text-muted-foreground mt-auto text-xs">Updated {new Date(item.refreshed_at).toLocaleString()}</p>
              </li>
            ))}
          </ul>
        </Page>
      )}
    </main>
  );
}
