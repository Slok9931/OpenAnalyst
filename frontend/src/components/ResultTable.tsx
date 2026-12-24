'use client';
import { plainDate } from './chartOptions';

/** A small result table: sticky header, right-aligned numbers, the first 50 rows. */
export function ResultTable({ columns, rows }: { columns: string[]; rows: unknown[][] }) {
  // Numbers that name something, such as an order or a year, are not grouped.
  const isName = columns.map((name) => /(^|[ _])(id|year)$/i.test(name));
  const numeric = columns.map((_, i) => rows.length > 0 && rows.every((row) => row[i] == null || typeof row[i] === 'number'));
  const align = (i: number) => (numeric[i] ? 'text-right tabular-nums' : 'text-left');

  return (
    <div className="space-y-2">
      <div role="region" aria-label="Result rows" tabIndex={0} className="focus-visible:ring-ring/50 max-h-72 overflow-auto rounded-lg border outline-none focus-visible:ring-3">
        <table className="w-full text-sm">
          <thead className="bg-muted sticky top-0">
            <tr>{columns.map((name, i) => <th key={i} scope="col" className={`px-3 py-2 font-semibold whitespace-nowrap ${align(i)}`}>{name}</th>)}</tr>
          </thead>
          <tbody>
            {rows.slice(0, 50).map((row, i) => (
              <tr key={i} className="hover:bg-muted/50 border-t">
                {row.map((value, j) => (
                  <td key={j} title={typeof value === 'string' ? value : undefined} className={`max-w-80 truncate px-3 py-1.5 ${align(j)}`}>
                    {value == null ? <span className="text-muted-foreground italic">null</span> : typeof value === 'number' ? value.toLocaleString(undefined, { maximumFractionDigits: 4, useGrouping: !isName[j] }) : plainDate(String(value))}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rows.length > 50 && <p className="text-muted-foreground text-xs">Showing 50 of {rows.length.toLocaleString()} rows.</p>}
    </div>
  );
}
