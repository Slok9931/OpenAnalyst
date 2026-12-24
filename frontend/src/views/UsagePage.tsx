'use client';
import { useQuery } from '@tanstack/react-query';
import { lazy, Suspense, useMemo, useState } from 'react';

import { Skeleton } from '@/components/ui/skeleton';
import { Segmented } from '@/kit/ui-patterns/segmented';

import { api } from '../api/client';
import { errorMessage } from '../api/errors';
import { daysOption } from '../components/chartOptions';
import { ErrorAlert, Page, PANEL, Stats } from '../components/Page';

// Loaded on demand, because ECharts is large.
const EChart = lazy(() => import('../components/EChart').then((m) => ({ default: m.EChart })));
const PERIODS = [7, 30, 90, 365].map((n) => ({ value: String(n), label: n === 365 ? '1 year' : `${n} days` }));

export function UsagePage() {
  const [days, setDays] = useState('30');
  const usage = useQuery({
    queryKey: ['usage', Number(days)],
    queryFn: async ({ signal }) =>
      (await api.GET('/api/v1/usage/summary', { params: { query: { days: Number(days) } }, signal })).data!,
  });
  const totals = usage.data?.totals;
  const groups = useMemo(() => usage.data?.groups ?? [], [usage.data]);
  const byDay = useMemo(() => daysOption(usage.data?.days ?? [], Number(days)), [usage.data, days]);
  const most = Math.max(...groups.map((g) => g.total_tokens));

  return (
    <Page
      title="Usage"
      description="Model calls, tokens and estimated cost."
      actions={<Segmented aria-label="Period" value={days} onChange={setDays} options={PERIODS} className="w-80 max-w-full" />}
    >
      {usage.isError && <ErrorAlert message={errorMessage(usage.error)} />}
      {usage.isPending && <Skeleton role="status" aria-label="Loading usage" className="h-64" />}
      {totals && groups.length === 0 && (
        <p className={`${PANEL} text-muted-foreground p-8 text-center text-sm`}>No model calls in this period. Ask a question to see usage here.</p>
      )}
      {totals && groups.length > 0 && (
        <>
          <Stats items={[['Calls', totals.calls.toLocaleString()], ['Tokens', totals.total_tokens.toLocaleString()], ['Estimated cost', `$${totals.cost_usd.toFixed(2)}`], ['Tokens per call', Math.round(totals.total_tokens / totals.calls).toLocaleString()]]} />
          {totals.calls_with_unknown_cost > 0 && <p className="text-muted-foreground text-sm">{totals.calls_with_unknown_cost} calls have no known price and are not in the cost.</p>}
          <div className={`${PANEL} p-5`}>
            <h2 className="mb-3 font-semibold">Tokens per day</h2>
            <Suspense fallback={<Skeleton className="h-60" />}>
              <EChart option={byDay} height={240} label={`Tokens per day in the last ${days} days`} />
            </Suspense>
          </div>
          <div className={`${PANEL} focus-visible:ring-ring/50 overflow-x-auto outline-none focus-visible:ring-3`} role="region" aria-label="Usage by model" tabIndex={0}>
            <table className="w-full text-sm">
              <thead className="bg-muted">
                <tr>{['Provider', 'Model', 'Calls', 'Tokens', 'Cost'].map((h, i) => <th key={h} className={`px-4 py-2.5 font-medium ${i > 1 ? 'text-right' : 'text-left'}`}>{h}</th>)}</tr>
              </thead>
              <tbody>
                {groups.map((g) => (
                  <tr key={`${g.provider}/${g.model}`} className="border-t tabular-nums">
                    <td className="px-4 py-3">{g.provider}</td>
                    <td className="px-4 py-3">{g.model}</td>
                    <td className="px-4 py-3 text-right">{g.calls.toLocaleString()}</td>
                    <td className="px-4 py-3 text-right">
                      {g.total_tokens.toLocaleString()}
                      <span aria-hidden="true" className="bg-muted mt-1.5 ms-auto block h-1 w-28 overflow-hidden rounded-full"><span className="bg-primary block h-full rounded-full" style={{ width: `${(g.total_tokens / most) * 100}%` }} /></span>
                    </td>
                    <td className="px-4 py-3 text-right">{g.calls_with_unknown_cost === g.calls ? 'Unknown' : `$${g.cost_usd.toFixed(4)}`}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </Page>
  );
}
