import { expect, test } from 'vitest';

import { barsOption, heatmapOption } from './chartOptions';
import { describeChart } from './chartSummary';

test('a short chart is read out in full, whichever way its bars run', () => {
  expect(describeChart(barsOption(['West', 'East'], [1200, 300]))).toBe('Bar chart. West: 1,200, East: 300.');
  expect(describeChart({ xAxis: { type: 'category', data: ['a'] }, series: [{ type: 'bar', data: [{ value: 5 }] }] })).toBe('Bar chart. a: 5.');
});

test('a long line gives its ends, highest and lowest', () => {
  const data = [5, 9, 2, 6, 7, 3, 8].map((value, i) => [`2025-0${i + 1}-01T00:00:00`, value]);
  expect(describeChart({ xAxis: { type: 'time' }, yAxis: { type: 'value' }, series: [{ type: 'line', data }] })).toBe(
    'Line chart. 7 points. First, 2025-01-01: 5. Last, 2025-07-01: 8. Highest, 2025-02-01: 9. Lowest, 2025-03-01: 2.',
  );
});

test('several series are named and only the first four are read', () => {
  const series = Array.from({ length: 6 }, (_, i) => ({ type: 'line', name: `s${i}`, data: [i] }));
  const text = describeChart({ xAxis: { data: ['x'] }, series });
  expect(text).toContain('s3: x: 3.');
  expect(text).not.toContain('s4');
  expect(text).toContain('And 2 more series.');
});

test('pies, scatters and heatmaps', () => {
  expect(describeChart({ series: { type: 'pie', data: [{ name: 'Shop', value: 3 }, { name: 'Web', value: 4 }] } })).toBe('Pie chart. Shop: 3, Web: 4.');
  expect(describeChart({ xAxis: { name: 'price' }, yAxis: { name: 'sold' }, series: [{ type: 'scatter', data: [[1, 8], [3, 2]] }] })).toBe(
    'Scatter chart. 2 points, price from 1 to 3, sold from 2 to 8.',
  );
  expect(describeChart(heatmapOption({ columns: ['a', 'b'], matrix: [[1, -0.8], [-0.8, 1]] } as never))).toBe('Heatmap. Strongest, a and b: -0.8.');
});

test('options that cannot be read give nothing instead of failing', () => {
  for (const option of [undefined, {}, { series: [] }, { series: [{ type: 'bar' }] }, { series: [{ type: 'bar', data: [null, 'x'] }] }]) expect(describeChart(option)).toBe('');
});
