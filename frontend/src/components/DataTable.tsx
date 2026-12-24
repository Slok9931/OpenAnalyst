'use client';
import { Dropdown } from '@/components/dropdown';
import { useVirtualizer } from '@tanstack/react-virtual';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';

import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { cn } from '@/lib/utils';
import { TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';

import { errorMessage } from '../api/errors';
import { useDatasetPreview } from '../hooks/useDatasets';
import { ErrorAlert } from './Page';

const PAGE_SIZES = [50, 100, 200]; // The API allows at most 200 rows per request.
const ROW_HEIGHT = 37;

function format(value: unknown): string {
  if (value === null || value === undefined) return 'null';
  return typeof value === 'object' ? JSON.stringify(value) : String(value);
}

export function DataTable({ datasetId }: { datasetId: string }) {
  const [page, setPage] = useState(0);
  const [pageSize, setPageSize] = useState(PAGE_SIZES[0]);
  const preview = useDatasetPreview(datasetId, pageSize, page * pageSize);
  const scrollRef = useRef<HTMLDivElement>(null);
  const { columns = [], rows = [], offset = 0, total_rows: total = 0 } = preview.data ?? {};

  // Only the rows in view are in the DOM.
  const virtualizer = useVirtualizer({
    count: rows.length,
    getScrollElement: () => scrollRef.current,
    estimateSize: () => ROW_HEIGHT,
    overscan: 8,
  });
  const visible = virtualizer.getVirtualItems();
  const above = visible[0]?.start ?? 0;
  const below = virtualizer.getTotalSize() - (visible.at(-1)?.end ?? 0);

  useEffect(() => {
    if (scrollRef.current) scrollRef.current.scrollTop = 0;
  }, [offset]);

  if (preview.isPending) {
    return <Skeleton role="status" aria-label="Loading rows" className="h-64" />;
  }
  if (!preview.data) return <ErrorAlert message={errorMessage(preview.error)} />;

  const isNumber = (dtype: string) => /INT|DOUBLE|FLOAT|DECIMAL|REAL/i.test(dtype);
  const pageCount = Math.max(1, Math.ceil(total / pageSize));
  const spacer = (height: number) =>
    height > 0 && (
      <tr aria-hidden="true">
        <td colSpan={columns.length} style={{ height }} />
      </tr>
    );

  return (
    <div className="space-y-3">
      {preview.isError && <ErrorAlert message={errorMessage(preview.error)} />}
      <div
        ref={scrollRef}
        role="region"
        aria-label="Data preview"
        aria-busy={preview.isFetching}
        tabIndex={0}
        className="focus-visible:ring-ring/50 outline-none focus-visible:ring-3 bg-card max-h-[62vh] overflow-auto rounded-xl border shadow-(--surface-shadow)"
      >
        <table className="w-full table-fixed text-sm" aria-rowcount={total + 1}>
          <colgroup>
            {columns.map((column) => (
              <col key={column.name} style={{ width: 192 }} />
            ))}
          </colgroup>
          <TableHeader className="bg-muted sticky top-0">
            <TableRow aria-rowindex={1}>
              {columns.map((column) => (
                <TableHead key={column.name} className={cn('truncate px-3', isNumber(column.dtype) && 'text-right')} title={`${column.name} (${column.dtype})`}>
                  {column.name}
                  <span className="text-muted-foreground ml-2 text-xs font-normal">
                    {column.dtype.toLowerCase()}
                  </span>
                </TableHead>
              ))}
            </TableRow>
          </TableHeader>
          <TableBody>
            {spacer(above)}
            {visible.map(({ index }) => (
              <TableRow
                key={offset + index}
                aria-rowindex={offset + index + 2}
                style={{ height: ROW_HEIGHT }}
              >
                {columns.map((column) => {
                  const value = rows[index][column.name];
                  return (
                    <TableCell
                      key={column.name}
                      title={format(value)}
                      className={cn('truncate px-3', value === null && 'text-muted-foreground italic', isNumber(column.dtype) && 'text-right tabular-nums')}
                    >
                      {format(value)}
                    </TableCell>
                  );
                })}
              </TableRow>
            ))}
            {spacer(below)}
          </TableBody>
        </table>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 text-sm">
        <p className="text-muted-foreground">
          {total === 0
            ? 'No rows'
            : `Rows ${(offset + 1).toLocaleString()}–${(offset + rows.length).toLocaleString()} of ${total.toLocaleString()}`}
        </p>
        <div className="flex items-center gap-2">
          <div className="flex items-center gap-2">
            Rows per page
            <Dropdown up label="Rows per page" className="w-24" value={String(pageSize)} options={PAGE_SIZES.map((n) => ({ value: String(n), label: String(n) }))}
              onChange={(v) => { setPageSize(Number(v)); setPage(0); }} />
          </div>
          <Button
            variant="outline"
            size="icon"
            aria-label="Previous page"
            disabled={page === 0}
            onClick={() => setPage(page - 1)}
          >
            <ChevronLeft />
          </Button>
          <span>
            Page {page + 1} of {pageCount.toLocaleString()}
          </span>
          <Button
            variant="outline"
            size="icon"
            aria-label="Next page"
            disabled={page + 1 >= pageCount || preview.isPlaceholderData}
            onClick={() => setPage(page + 1)}
          >
            <ChevronRight />
          </Button>
        </div>
      </div>
    </div>
  );
}
