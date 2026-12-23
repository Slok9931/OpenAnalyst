'use client';
import { BarChart, HeatmapChart, LineChart, PieChart, ScatterChart } from 'echarts/charts';
import {
  AriaComponent,
  GridComponent,
  TooltipComponent,
  VisualMapComponent,
} from 'echarts/components';
import { type EChartsCoreOption, init, use } from 'echarts/core';
import { CanvasRenderer } from 'echarts/renderers';
import { useEffect, useRef } from 'react';

import { useTheme } from 'next-themes';

use([
  BarChart,
  HeatmapChart,
  LineChart,
  PieChart,
  ScatterChart,
  AriaComponent,
  GridComponent,
  TooltipComponent,
  VisualMapComponent,
  CanvasRenderer,
]);

export interface EChartProps {
  option: EChartsCoreOption;
  label: string;
  height?: number;
}

export function EChart({ option, label, height = 260 }: EChartProps) {
  const ref = useRef<HTMLDivElement>(null);
  const dark = useTheme().resolvedTheme === 'dark';

  useEffect(() => {
    const element = ref.current!;
    const chart = init(element, dark ? 'dark' : undefined);
    // richText tooltips keep values from the file from being read as HTML.
    chart.setOption({
      backgroundColor: 'transparent',
      color: ['#3f6fd8', '#2a9d8f', '#d98a2b', '#8a63d2', '#c2566b', '#6b7a99'],
      ...option,
      tooltip: { renderMode: 'richText', ...(option.tooltip as object) },
    });
    const observer = new ResizeObserver(() => chart.resize());
    observer.observe(element);
    return () => {
      observer.disconnect();
      chart.dispose();
    };
  }, [option, height, dark]);

  return <div ref={ref} role="img" aria-label={label} style={{ height }} />;
}
