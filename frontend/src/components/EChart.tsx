'use client';
import { BarChart, HeatmapChart, LineChart, PieChart, ScatterChart } from 'echarts/charts';
import {
  AriaComponent,
  GridComponent,
  LegendComponent,
  TooltipComponent,
  VisualMapComponent,
} from 'echarts/components';
import { type EChartsCoreOption, init, use } from 'echarts/core';
import { CanvasRenderer } from 'echarts/renderers';
import { useEffect, useId, useMemo, useRef, useState } from 'react';

import { resolveCssColor, watchTheme } from '@/kit/shader/colour';

import { describeChart } from './chartSummary';
import { type ChartColors, themeOption } from './chartTheme';

use([
  BarChart,
  HeatmapChart,
  LineChart,
  PieChart,
  ScatterChart,
  AriaComponent,
  GridComponent,
  LegendComponent,
  TooltipComponent,
  VisualMapComponent,
  CanvasRenderer,
]);

export interface EChartProps {
  option: EChartsCoreOption;
  label: string;
  height?: number;
}

function readColors(host: HTMLElement): ChartColors {
  const read = (token: string) => `rgb(${resolveCssColor(host, `var(--${token})`).map((v) => Math.round(v * 255)).join(', ')})`;
  return { primary: read('chart-1'), card: read('card'), text: read('foreground'), muted: read('muted-foreground'), border: read('border') };
}

export function EChart({ option, label, height = 260 }: EChartProps) {
  const ref = useRef<HTMLDivElement>(null);
  const [colors, setColors] = useState<ChartColors>();
  const summary = useMemo(() => describeChart(option), [option]);
  const summaryId = useId();

  // Follows the selected theme: preset, imported CSS and light or dark.
  useEffect(() => {
    const update = () => {
      const next = readColors(ref.current!);
      setColors((old) => (JSON.stringify(old) === JSON.stringify(next) ? old : next));
    };
    update();
    return watchTheme(update);
  }, []);

  useEffect(() => {
    if (!colors) return;
    const element = ref.current!;
    const chart = init(element);
    const themed = themeOption(option, colors);
    chart.setOption({ ...themed, textStyle: { fontFamily: getComputedStyle(element).fontFamily, ...themed.textStyle } });
    const observer = new ResizeObserver(() => chart.resize());
    observer.observe(element);
    return () => {
      observer.disconnect();
      chart.dispose();
    };
  }, [option, height, colors]);

  return (
    <div className="relative">
      <div ref={ref} role="img" aria-label={label} aria-describedby={summary ? summaryId : undefined} style={{ height }} />
      {/* The drawing is a canvas, so its figures are also given as text. */}
      {summary && <p id={summaryId} className="sr-only">{summary}</p>}
    </div>
  );
}
