'use client';
import { Dropdown } from '@/components/dropdown';
import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';

import { api } from '../api/client';
import { errorMessage } from '../api/errors';
import { ErrorAlert, Page } from '../components/Page';

export function UsagePage() {
  const [days, setDays] = useState(30);
  const usage = useQuery({
    queryKey: ['usage', days],
    queryFn: async ({ signal }) =>
      (await api.GET('/api/v1/usage/summary', { params: { query: { days } }, signal })).data!,
  });
  const totals = usage.data?.totals;

  return (
    <Page title="Usage" description="Model calls, tokens and estimated cost.">
      <Dropdown label="Period" className="w-48" value={String(days)} onChange={(v) => setDays(Number(v))} options={[7, 30, 90, 365].map((n) => ({ value: String(n), label: `Last ${n} days` }))} />
      {usage.isError && <ErrorAlert message={errorMessage(usage.error)} />}
      {usage.isPending && <p role="status">Loading usage…</p>}
      {totals && (
        <>
          <dl className="grid gap-4 sm:grid-cols-3">
            {[
              ['Calls', totals.calls.toLocaleString()],
              ['Tokens', totals.total_tokens.toLocaleString()],
              ['Estimated cost', `$${totals.cost_usd.toFixed(4)}`],
            ].map(([label, value]) => (
              <div key={label} className="bg-card rounded-xl border p-5">
                <dt className="text-muted-foreground text-sm">{label}</dt>
                <dd className="text-3xl font-bold">{value}</dd>
              </div>
            ))}
          </dl>
          {totals.calls_with_unknown_cost > 0 && <p className="text-sm">{totals.calls_with_unknown_cost} calls have no known price and are not in the cost.</p>}
          <div className="bg-card overflow-x-auto rounded-xl border">
            <table className="w-full text-sm">
              <thead className="bg-muted text-left">
                <tr>{['Provider', 'Model', 'Calls', 'Tokens', 'Cost'].map((h) => <th key={h} className="p-3">{h}</th>)}</tr>
              </thead>
              <tbody>
                {usage.data!.groups.map((g) => (
                  <tr key={`${g.provider}/${g.model}`} className="border-t">
                    <td className="p-3">{g.provider}</td>
                    <td className="p-3">{g.model}</td>
                    <td className="p-3">{g.calls.toLocaleString()}</td>
                    <td className="p-3">{g.total_tokens.toLocaleString()}<span className="bg-muted mt-1 block h-1.5 w-32 rounded-full"><span className="bg-primary block h-full rounded-full" style={{ width: `${(g.total_tokens / (totals.total_tokens || 1)) * 100}%` }} /></span></td>
                    <td className="p-3">{g.calls_with_unknown_cost === g.calls ? 'Unknown' : `$${g.cost_usd.toFixed(4)}`}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {usage.data!.groups.length === 0 && <p className="p-3 text-sm">No model calls in this period.</p>}
          </div>
        </>
      )}
    </Page>
  );
}
