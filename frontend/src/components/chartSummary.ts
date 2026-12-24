/* eslint-disable @typescript-eslint/no-explicit-any -- ECharts options are untyped JSON */
import { format, plainDate } from './chartOptions';

const LISTED = 6; // Up to this many points are all read out.
const SERIES = 4;

const list = (value: any): any[] => (Array.isArray(value) ? value : value == null ? [] : [value]);
const isNumber = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value);
const count = (n: number, one: string) => `${n.toLocaleString()} ${one}${n === 1 ? '' : 's'}`;
const range = (values: number[]) => `${format(values.reduce((a, b) => Math.min(a, b)))} to ${format(values.reduce((a, b) => Math.max(a, b)))}`;

interface Point { name: string; value: number }

/** The points of a bar, line or pie series, whichever way round its axes are. */
function pointsOf(series: any, option: any): Point[] {
  const x = list(option.xAxis)[0];
  const y = list(option.yAxis)[0];
  const sideways = y?.type === 'category' && x?.type !== 'category';
  const names = list((sideways ? y : x)?.data).map((name) => name?.value ?? name);
  return list(series.data).flatMap((item, i) => {
    const raw = item?.value ?? item;
    const pair = Array.isArray(raw);
    const value = pair ? raw[sideways ? 0 : 1] : raw;
    const key = pair ? raw[sideways ? 1 : 0] : undefined;
    const name = item?.name ?? (isNumber(key) ? (names[key] ?? key) : key) ?? names[i] ?? `item ${i + 1}`;
    return isNumber(value) ? [{ name: plainDate(String(name)), value }] : [];
  });
}

function describePoints(points: Point[], ordered: boolean): string {
  const say = (point: Point) => `${point.name}: ${format(point.value)}`;
  if (points.length <= LISTED) return `${points.map(say).join(', ')}.`;
  const high = points.reduce((a, b) => (b.value > a.value ? b : a));
  const low = points.reduce((a, b) => (b.value < a.value ? b : a));
  const ends = ordered ? ` First, ${say(points[0])}. Last, ${say(points.at(-1)!)}.` : '';
  return `${count(points.length, 'point')}.${ends} Highest, ${say(high)}. Lowest, ${say(low)}.`;
}

/** The figures of a chart in words, for people who cannot see it. Empty if they cannot be read. */
export function describeChart(option: any): string {
  const all = list(option?.series);
  const parts = all.slice(0, SERIES).map((series) => {
    const name = all.length > 1 && series.name ? `${series.name}: ` : '';
    if (series.type === 'heatmap') {
      const [xs, ys] = [option.xAxis, option.yAxis].map((axis) => list(list(axis)[0]?.data));
      // A column against itself, and the mirrored half, say nothing new.
      const seen = new Set<string>();
      const cells = list(series.data).map((d) => d?.value ?? d).filter(([x, y, value]) => {
        const key = [String(xs[x]), String(ys[y])].sort().join('\n');
        if (!isNumber(value) || xs[x] === ys[y] || seen.has(key)) return false;
        return seen.add(key);
      });
      const top = cells.sort((a, b) => Math.abs(b[2]) - Math.abs(a[2])).slice(0, 3);
      return top.length ? `${name}Strongest, ${top.map(([x, y, value]) => `${ys[y]} and ${xs[x]}: ${format(value)}`).join(', ')}.` : '';
    }
    if (series.type === 'scatter') {
      const pairs = list(series.data).map((d) => d?.value ?? d).filter((d) => Array.isArray(d) && isNumber(d[0]) && isNumber(d[1]));
      if (!pairs.length) return '';
      const [x, y] = [option.xAxis, option.yAxis].map((axis, i) => list(axis)[0]?.name || ['across', 'up'][i]);
      return `${name}${count(pairs.length, 'point')}, ${x} from ${range(pairs.map((d) => d[0]))}, ${y} from ${range(pairs.map((d) => d[1]))}.`;
    }
    const points = pointsOf(series, option);
    return points.length ? name + describePoints(points, series.type === 'line') : '';
  });
  if (all.length > SERIES) parts.push(`And ${all.length - SERIES} more series.`);
  const text = parts.filter(Boolean).join(' ');
  if (!text) return '';
  const kind = ({ bar: 'Bar chart', line: 'Line chart', pie: 'Pie chart', scatter: 'Scatter chart', heatmap: 'Heatmap' } as any)[all[0].type];
  return kind ? `${kind}. ${text}` : text;
}
