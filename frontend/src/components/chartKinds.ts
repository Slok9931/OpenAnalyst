import { ChartColumn, ChartLine, ChartScatter, Hash, type LucideIcon, Table2 } from 'lucide-react';

import type { Schemas } from '../api/client';

export const CHART_ICONS: Record<Schemas['DashboardChartPreview']['kind'], LucideIcon> = {
  bar: ChartColumn, line: ChartLine, scatter: ChartScatter, kpi: Hash, table: Table2,
};
