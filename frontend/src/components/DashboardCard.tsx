'use client';
import { Link } from '@/src/router';

import type { Schemas } from '../api/client';
import { ago } from './ago';
import { CHART_ICONS } from './chartKinds';
import { PANEL } from './Page';

/** A dashboard and the first charts on it. */
export function DashboardCard({ dashboard }: { dashboard: Schemas['DashboardListItem'] }) {
  const { id, name, item_count: count, charts, updated_at } = dashboard;
  const more = count - charts.length;
  return (
    <li className={`${PANEL} hover:border-ring focus-within:border-ring relative flex min-w-0 flex-col gap-3 p-4 transition-colors`}>
      <div>
        <Link to={`/dashboards/${id}`} className="block truncate font-semibold outline-none after:absolute after:inset-0 after:rounded-xl focus-visible:after:ring-2 focus-visible:after:ring-ring">{name}</Link>
        <p className="text-muted-foreground text-xs">{count} {count === 1 ? 'chart' : 'charts'}, changed {ago(updated_at)}</p>
      </div>
      <ul className="text-muted-foreground space-y-1.5 text-sm">
        {charts.map((chart, index) => {
          const Icon = CHART_ICONS[chart.kind];
          return <li key={index} className="flex items-center gap-2"><Icon className="text-primary size-4 shrink-0" /><span className="truncate">{chart.title}</span></li>;
        })}
        {more > 0 && <li className="ps-6 text-xs">and {more} more</li>}
        {count === 0 && <li>Nothing pinned yet</li>}
      </ul>
    </li>
  );
}
