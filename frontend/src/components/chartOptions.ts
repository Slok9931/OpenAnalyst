import type { Schemas } from '../api/client';

// Mid tones that stay readable on both light and dark cards.
const COLOR = '#3f6fd8';
const SECOND = '#5b8def';
const LINE = { lineStyle: { color: 'rgba(128,140,160,0.22)' } };
const GRID = { left: 8, right: 16, top: 16, bottom: 8, containLabel: true };
const short = (text: string) => (text.length > 18 ? `${text.slice(0, 17)}…` : text);
export const format = (value: number) =>
  value.toLocaleString(undefined, { maximumSignificantDigits: 4 });

/** Horizontal bars, first item at the top. */
export function barsOption(labels: string[], values: number[], unit = '') {
  return {
    grid: GRID,
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    xAxis: { type: 'value', splitLine: LINE, axisLabel: { formatter: `{value}${unit}` } },
    yAxis: { type: 'category', data: labels, inverse: true, axisTick: { show: false }, axisLabel: { formatter: short } },
    series: [{ type: 'bar', data: values, barMaxWidth: 22, itemStyle: { color: COLOR } }],
  };
}

export function histogramOption({ bins }: Schemas['Histogram']) {
  return {
    grid: GRID,
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    xAxis: {
      type: 'category',
      data: bins.map((bin) => `${format(bin.start)} to ${format(bin.end)}`),
      axisLabel: { formatter: (text: string) => text.split(' to ')[0], hideOverlap: true },
    },
    yAxis: { type: 'value', splitLine: LINE },
    series: [
      {
        type: 'bar',
        data: bins.map((bin) => bin.count),
        barCategoryGap: '2%',
        itemStyle: { color: SECOND },
      },
    ],
  };
}

export function heatmapOption({ columns, matrix }: Schemas['Correlation']) {
  const data = matrix.flatMap((row, y) =>
    row.flatMap((value, x) => (value === null ? [] : [[x, y, value]])),
  );
  const axis = { type: 'category', data: columns, axisLabel: { formatter: short } };
  return {
    grid: { ...GRID, bottom: 56 },
    tooltip: {
      formatter: ({ value: [x, y, r] }: { value: number[] }) =>
        `${columns[y]} × ${columns[x]}: ${r.toFixed(2)}`,
    },
    xAxis: { ...axis, axisLabel: { ...axis.axisLabel, rotate: 45 } },
    yAxis: { ...axis, inverse: true },
    visualMap: {
      min: -1,
      max: 1,
      calculable: true,
      orient: 'horizontal',
      left: 'center',
      bottom: 0,
      inRange: { color: ['#b5523b', '#eef1f5', '#2456c7'] },
    },
    series: [{ type: 'heatmap', data }],
  };
}
