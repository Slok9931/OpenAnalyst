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

import { useThemeStore } from '../store/themeStore';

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
  const dark = useThemeStore((state) => state.dark);

  useEffect(() => {
    const element = ref.current!;
    const chart = init(element, dark ? 'dark' : undefined);
    // richText tooltips keep values from the file from being read as HTML.
    chart.setOption({
      backgroundColor: 'transparent',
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
