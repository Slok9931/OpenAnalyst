import { expect, it } from 'vitest';

import type { Chart } from '../api/ask';
import { editChart } from './chartEdit';
import { barsOption } from './chartOptions';

const chart: Chart = { kind: 'bar', option: barsOption(['a', 'b'], [1, 5]), kpi: null, note: null };

it('applies chart commands and leaves questions for the model', () => {
  expect(editChart(chart, 'make it a pie chart')?.kind).toBe('pie');
  expect(editChart(chart, 'show the top 1 in the chart')?.option?.yAxis.data).toEqual(['b']);
  expect(editChart(chart, 'make it red')?.option?.userColor).toBe('#b5523b');
  expect(editChart(chart, 'only the top 3')).toBeNull();
});

it('dates at midnight are shown without a time', () => {
  const line = { kind: 'line' as const, kpi: null, note: null, option: { series: [{ data: [['2025-01-01T00:00:00', 5], ['2025-02-01T09:30:00', 7]] }] } };
  expect(editChart(line, 'make it a bar chart')!.option!.yAxis.data).toEqual(['2025-01-01', '2025-02-01T09:30:00']);
});
