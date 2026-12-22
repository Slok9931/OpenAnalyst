/* eslint-disable @typescript-eslint/no-explicit-any -- event payloads and ECharts options are untyped JSON */
import type { Chart } from '../api/ask';
import { barsOption } from './chartOptions';

const COLORS: Record<string, string> = {
  blue: '#3d7ab5', teal: '#2a9d8f', green: '#4f8a4b', red: '#b5523b', orange: '#c9772e', grey: '#7a8496', gray: '#7a8496',
};
const TYPE = /^(?:make|change|switch|turn) (?:it|this|the chart)(?: in)?(?: to)?(?: a)? (bar|line|pie)(?: chart)?\.?$/i;
const COLOR = /^(?:make|change) (?:it|the chart|the colou?r)(?: to)? (\w+)\.?$/i;
const TOP = /^show (?:the )?top (\d+) (?:in|on) the chart\.?$/i;

/** Apply a chart command without asking the model. Returns null if the text is not one. */
export function editChart(chart: Chart, text: string): Chart | null {
  const option = chart.option;
  if (!option) return null;
  const color = COLORS[COLOR.exec(text)?.[1].toLowerCase() ?? ''];
  if (color) {
    const series = option.series.map((s: any) => ({ ...s, itemStyle: { color }, lineStyle: { color } }));
    return { ...chart, option: { ...option, series } };
  }
  const type = TYPE.exec(text)?.[1].toLowerCase() as 'bar' | 'line' | 'pie' | undefined;
  const top = Number(TOP.exec(text)?.[1] ?? 0);
  if ((!type && !top) || chart.kind === 'scatter') return null;

  const data: any[] = option.series[0].data;
  let pairs: [string, number][] = data.map((item, i) => {
    if (Array.isArray(item)) return [String(item[0]), item[1]];
    if (chart.kind === 'pie') return [item.name, item.value];
    return [(chart.kind === 'bar' ? option.yAxis : option.xAxis).data[i], item];
  });
  if (top) pairs = [...pairs].sort((a, b) => b[1] - a[1]).slice(0, top);
  const kind = type ?? (chart.kind as 'bar' | 'line' | 'pie');
  const labels = pairs.map(([label]) => label);
  const values = pairs.map(([, value]) => value);
  const next =
    kind === 'bar'
      ? barsOption(labels, values)
      : kind === 'line'
        ? { grid: { containLabel: true }, tooltip: { trigger: 'axis' }, xAxis: { type: 'category', data: labels }, yAxis: { type: 'value' }, series: [{ type: 'line', data: values }] }
        : { tooltip: { trigger: 'item' }, series: [{ type: 'pie', data: pairs.map(([name, value]) => ({ name, value })) }] };
  return { ...chart, kind, option: next };
}
