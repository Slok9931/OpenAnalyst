import type { Schemas } from '../api/client';

// No colours here: EChart paints every chart from the selected theme (see chartTheme.ts).
const GRID = { left: 8, right: 16, top: 16, bottom: 8, containLabel: true };
const short = (text: string) => (text.length > 18 ? `${text.slice(0, 17)}…` : text);
export const format = (value: number) =>
  value.toLocaleString(undefined, { maximumSignificantDigits: 4 });

/** Horizontal bars, first item at the top. */
export function barsOption(labels: string[], values: number[], unit = '') {
  return {
    grid: GRID,
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    xAxis: { type: 'value', axisLabel: { formatter: `{value}${unit}`, hideOverlap: true } },
    yAxis: { type: 'category', data: labels, inverse: true, axisTick: { show: false }, axisLabel: { formatter: short } },
    series: [{ type: 'bar', data: values, barMaxWidth: 22 }],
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
    yAxis: { type: 'value' },
    series: [
      {
        type: 'bar',
        data: bins.map((bin) => bin.count),
        barCategoryGap: '2%',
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
    },
    series: [{ type: 'heatmap', data }],
  };
}
