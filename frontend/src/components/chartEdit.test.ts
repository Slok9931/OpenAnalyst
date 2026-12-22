import { expect, it } from 'vitest';

import type { Chart } from '../api/ask';
import { editChart } from './chartEdit';
import { barsOption } from './chartOptions';

const chart: Chart = { kind: 'bar', option: barsOption(['a', 'b'], [1, 5]), kpi: null, note: null };

it('applies chart commands and leaves questions for the model', () => {
  expect(editChart(chart, 'make it a pie chart')?.kind).toBe('pie');
  expect(editChart(chart, 'show the top 1 in the chart')?.option?.yAxis.data).toEqual(['b']);
  expect(editChart(chart, 'make it red')?.option?.series[0].itemStyle.color).toBe('#b5523b');
  expect(editChart(chart, 'only the top 3')).toBeNull();
});
