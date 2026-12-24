'use client';
import { useMutation } from '@tanstack/react-query';
import { type FormEvent, useState } from 'react';

import { Dropdown } from '@/components/dropdown';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';

import type { Chart } from '../api/ask';
import { api, type Schemas } from '../api/client';
import { errorMessage } from '../api/errors';
import { EChart } from './EChart';
import { ErrorAlert, PANEL } from './Page';
import { ResultTable } from './ResultTable';

type Period = NonNullable<Schemas['ForecastRequest']['period']>;
const PERIODS = [{ value: '', label: 'Automatic period' }, ...['day', 'week', 'month', 'quarter', 'year'].map((p) => ({ value: p, label: `By ${p}` }))];

export function Forecast({ datasetId, columns }: { datasetId: string; columns: Schemas['ColumnProfile'][] }) {
  const dates = columns.filter((c) => /^(DATE|TIMESTAMP)/.test(c.dtype)).map((c) => ({ value: c.name, label: c.name }));
  const numbers = columns.filter((c) => ['numeric', 'currency'].includes(c.semantic_type)).flatMap((c) => [
    { value: `sum:${c.name}`, label: `Total ${c.name}` },
    { value: `avg:${c.name}`, label: `Average ${c.name}` },
  ]);
  const [date, setDate] = useState(dates[0]?.value ?? '');
  const [measure, setMeasure] = useState(numbers[0]?.value ?? '');
  const [period, setPeriod] = useState('');
  const [horizon, setHorizon] = useState('6');

  const forecast = useMutation({
    mutationFn: async () => {
      const params = { path: { dataset_id: datasetId } };
      const body = {
        date_column: date,
        value_column: measure ? measure.slice(4) : null,
        aggregate: measure.startsWith('avg:') ? ('avg' as const) : ('sum' as const),
        period: (period || null) as Period | null,
        horizon: Number(horizon),
      };
      return (await api.POST('/api/v1/datasets/{dataset_id}/forecast', { params, body })).data!;
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    forecast.mutate();
  }

  const found = forecast.data;
  const chart = found?.chart as Chart | undefined;
  return (
    <section className={`${PANEL} space-y-4 p-5`}>
      <div>
        <h2 className="text-base font-semibold">Forecast</h2>
        <p className="text-muted-foreground text-sm">Continues a measure over time, and says how far off the same method was on past data.</p>
      </div>
      {dates.length === 0 ? <p className="text-muted-foreground text-sm">This needs a date column. If your dates are text, turn them into dates under Prepare, Clean.</p> : (
        <form onSubmit={submit} className="flex flex-wrap items-center gap-2">
          <Dropdown label="Measure" className="w-full sm:w-56" value={measure} onChange={setMeasure} options={[...numbers, { value: '', label: 'Number of rows' }]} />
          <Dropdown label="Date column" className="w-full sm:w-44" value={date} onChange={setDate} options={dates} />
          <Dropdown label="Period" className="w-full sm:w-44" value={period} onChange={setPeriod} options={PERIODS} />
          <label className="flex items-center gap-2 text-sm">
            <Input type="number" min={1} max={60} required className="bg-card h-10 w-20" value={horizon} onChange={(event) => setHorizon(event.target.value)} aria-label="Periods to forecast" />
            periods ahead
          </label>
          <Button type="submit" size="lg" disabled={forecast.isPending}>{forecast.isPending ? 'Forecasting…' : 'Forecast'}</Button>
        </form>
      )}
      {forecast.isError && <ErrorAlert message={errorMessage(forecast.error)} />}
      {found && (
        <div className="space-y-4 border-t pt-4" aria-live="polite">
          <p className="wrap-break-word">{found.summary}</p>
          {chart?.option && <EChart option={chart.option} label={found.summary} height={320} />}
          <ul className="text-muted-foreground list-disc space-y-1 ps-5 text-sm">{found.notes.map((text) => <li key={text}>{text}</li>)}</ul>
          <details>
            <summary className="w-fit cursor-pointer text-sm font-medium">Details</summary>
            <div className="mt-3 space-y-3">
              <ResultTable columns={[found.period, 'forecast', 'low', 'high']} rows={found.forecast.map((p) => [p.date, p.value, p.low, p.high])} />
              <pre className="bg-muted overflow-auto rounded-md p-3 text-sm whitespace-pre-wrap">{found.sql}</pre>
            </div>
          </details>
        </div>
      )}
    </section>
  );
}
