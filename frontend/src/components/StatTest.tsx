'use client';
import { useMutation } from '@tanstack/react-query';
import { type FormEvent, useState } from 'react';

import { Dropdown } from '@/components/dropdown';
import { Button } from '@/components/ui/button';

import type { Chart } from '../api/ask';
import { api, type Schemas } from '../api/client';
import { errorMessage } from '../api/errors';
import { EChart } from './EChart';
import { ErrorAlert, PANEL } from './Page';
import { ResultTable } from './ResultTable';

const TESTABLE = ['numeric', 'currency', 'category', 'boolean'];

export function StatTest({ datasetId, columns }: { datasetId: string; columns: Schemas['ColumnProfile'][] }) {
  const options = columns.filter((c) => TESTABLE.includes(c.semantic_type)).map((c) => ({ value: c.name, label: c.name, hint: c.semantic_type }));
  const [a, setA] = useState(options[0]?.value ?? '');
  const [b, setB] = useState(options[1]?.value ?? '');
  const test = useMutation({
    mutationFn: async () => {
      const params = { path: { dataset_id: datasetId } };
      return (await api.POST('/api/v1/datasets/{dataset_id}/tests', { params, body: { column_a: a, column_b: b } })).data!;
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    test.mutate();
  }

  const found = test.data;
  const chart = found?.chart as Chart | undefined;
  return (
    <section className={`${PANEL} space-y-4 p-5`}>
      <div>
        <h2 className="text-base font-semibold">Are two columns related?</h2>
        <p className="text-muted-foreground text-sm">Pick two columns. The right test is chosen for you and explained in plain English.</p>
      </div>
      {options.length < 2 ? <p className="text-muted-foreground text-sm">This needs at least two numeric or category columns.</p> : (
        <form onSubmit={submit} className="flex flex-wrap items-center gap-2">
          <Dropdown label="First column" className="w-full sm:w-56" value={a} onChange={setA} options={options} />
          <span className="text-muted-foreground text-sm">and</span>
          <Dropdown label="Second column" className="w-full sm:w-56" value={b} onChange={setB} options={options} />
          <Button type="submit" size="lg" disabled={test.isPending || !a || !b || a === b}>{test.isPending ? 'Testing…' : 'Test'}</Button>
        </form>
      )}
      {test.isError && <ErrorAlert message={errorMessage(test.error)} />}
      {found && (
        <div className="space-y-4 border-t pt-4" aria-live="polite">
          <h3 className="font-semibold wrap-break-word">{found.question}</h3>
          <p className="wrap-break-word">{found.summary}</p>
          {found.warnings.length > 0 && <ul className="text-muted-foreground list-disc space-y-1 ps-5 text-sm">{found.warnings.map((text) => <li key={text}>{text}</li>)}</ul>}
          {chart?.option && <EChart option={chart.option} label={`Chart: ${found.question}`} height={260} />}
          <details>
            <summary className="w-fit cursor-pointer text-sm font-medium">Details</summary>
            <div className="mt-3 space-y-3">
              <p className="text-muted-foreground text-sm">{found.test_name}: statistic {found.statistic.toPrecision(4)}, p-value {found.p_value < 0.0001 ? 'below 0.0001' : found.p_value.toPrecision(3)}, {found.effect_name} {found.effect_size.toFixed(3)}.</p>
              <ResultTable columns={found.result.columns.map((c) => c.name)} rows={found.result.rows} />
              <pre className="bg-muted overflow-auto rounded-md p-3 text-sm whitespace-pre-wrap">{found.sql}</pre>
            </div>
          </details>
        </div>
      )}
    </section>
  );
}
