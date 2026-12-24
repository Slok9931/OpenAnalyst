'use client';
import { closestCenter, DndContext, type DragEndEvent, KeyboardSensor, PointerSensor, useSensor, useSensors } from '@dnd-kit/core';
import { rectSortingStrategy, SortableContext, sortableKeyboardCoordinates, useSortable } from '@dnd-kit/sortable';
import { CSS } from '@dnd-kit/utilities';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { FoldHorizontal, GripVertical, RefreshCw, Trash2, UnfoldHorizontal, X } from 'lucide-react';
import { useRouter } from 'next/navigation';
import { useState } from 'react';

import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from '@/components/ui/alert-dialog';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { useBreadcrumbLabel } from '@/kit/shell/breadcrumbs';
import { Link, useParams } from '@/src/router';

import type { Chart } from '../api/ask';
import { api } from '../api/client';
import { errorMessage } from '../api/errors';
import { ago } from '../components/ago';
import { ChartBody } from '../components/ChartBody';
import { moveItem, toLayout } from '../components/dashboardLayout';
import { ExportMenu } from '../components/ExportMenu';
import { ErrorAlert, Page, PANEL, usePageTitle } from '../components/Page';
import { RichText } from '../components/RichText';
import { ShareDialog } from '../components/ShareDialog';
import { type Dashboard, type DashboardItem, useDashboard, useDashboardChange } from '../hooks/useDashboards';

/** Text that turns into an input when pressed, and saves on Enter or when left. */
function EditableText({ value, text = value, label, max, className, onSave }: { value: string; text?: string; label: string; max: number; className?: string; onSave: (value: string) => void }) {
  const [editing, setEditing] = useState(false);
  if (!editing) return <button type="button" aria-label={`${label}: ${value}. Press to rename`} className={`hover:bg-muted -mx-1.5 max-w-full rounded-md px-1.5 text-left wrap-break-word ${className}`} onClick={() => setEditing(true)}>{text}</button>;
  return (
    <input
      autoFocus aria-label={label} defaultValue={value} maxLength={max} className={`bg-card w-full rounded-md border px-1.5 ${className}`}
      onKeyDown={(event) => { if (event.key === 'Enter') event.currentTarget.blur(); if (event.key === 'Escape') setEditing(false); }}
      onBlur={(event) => { const next = event.target.value.trim(); setEditing(false); if (next && next !== value) onSave(next); }}
    />
  );
}

function Tile({ item, onChange, onRemove }: { item: DashboardItem; onChange: (change: Partial<DashboardItem>) => void; onRemove: () => void }) {
  const { attributes, listeners, setNodeRef, setActivatorNodeRef, transform, transition, isDragging } = useSortable({ id: item.id });
  const wide = item.width === 2;
  return (
    <li ref={setNodeRef} style={{ transform: CSS.Translate.toString(transform), transition }} className={`${PANEL} flex min-w-0 flex-col gap-3 p-4 ${wide ? 'lg:col-span-2' : ''} ${isDragging ? 'relative z-10 opacity-80 shadow-xl' : ''}`}>
      <div className="flex items-start gap-1">
        <button ref={setActivatorNodeRef} type="button" {...attributes} {...listeners} aria-label={`Move ${item.title}`} className="text-muted-foreground hover:text-foreground -ms-1 cursor-grab touch-none rounded-md p-1.5 active:cursor-grabbing"><GripVertical className="size-4" /></button>
        <div className="min-w-0 flex-1"><EditableText value={item.title} label="Title" max={300} className="font-semibold" onSave={(title) => onChange({ title })} /></div>
        <Button variant="ghost" size="icon-sm" className="max-lg:hidden" aria-label={wide ? `Make ${item.title} narrower` : `Make ${item.title} wider`} onClick={() => onChange({ width: wide ? 1 : 2 })}>{wide ? <FoldHorizontal /> : <UnfoldHorizontal />}</Button>
        <Button variant="ghost" size="icon-sm" aria-label={`Remove ${item.title}`} onClick={onRemove}><X /></Button>
      </div>
      {item.error && <ErrorAlert message={`Could not refresh. This is the last result. ${item.error}`} />}
      <ChartBody chart={item.chart as Chart} result={item.result} label={`Chart: ${item.title}`} />
      {item.note && <RichText text={item.note} className="text-muted-foreground text-sm" />}
      <details className="mt-auto">
        <summary className="text-muted-foreground w-fit cursor-pointer text-xs">Updated {ago(item.refreshed_at)}</summary>
        <pre className="bg-muted mt-2 overflow-auto rounded-md p-3 text-xs whitespace-pre-wrap">{item.sql}</pre>
      </details>
    </li>
  );
}

function Board({ dashboard }: { dashboard: Dashboard }) {
  const queryClient = useQueryClient();
  const router = useRouter();
  const { id, items } = dashboard;
  const path = { dashboard_id: id };
  const [deleting, setDeleting] = useState(false);
  useBreadcrumbLabel(dashboard.name);
  usePageTitle(dashboard.name);

  const update = useDashboardChange(id, async (body: { name?: string; items?: ReturnType<typeof toLayout> }) =>
    (await api.PATCH('/api/v1/dashboards/{dashboard_id}', { params: { path }, body })).data!);
  const unpin = useDashboardChange(id, async (itemId: string) =>
    (await api.DELETE('/api/v1/dashboards/{dashboard_id}/items/{item_id}', { params: { path: { ...path, item_id: itemId } } })).data!);
  const refresh = useDashboardChange(id, async (_: void) =>
    (await api.POST('/api/v1/dashboards/{dashboard_id}/refresh', { params: { path } })).data!);
  const remove = useMutation({
    mutationFn: () => api.DELETE('/api/v1/dashboards/{dashboard_id}', { params: { path } }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['dashboards'], exact: true });
      router.replace('/dashboards');
    },
  });

  function arrange(next: DashboardItem[]) {
    queryClient.setQueryData(['dashboards', id], { ...dashboard, items: next });
    update.mutate({ items: toLayout(next) });
  }
  function onDragEnd({ active, over }: DragEndEvent) {
    const next = moveItem(items, String(active.id), over ? String(over.id) : undefined);
    if (next) arrange(next);
  }
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );
  // Said while a chart is moved with the keyboard. The default would read out ids.
  const place = (over: { id: string | number } | null) => (over ? `place ${items.findIndex((item) => item.id === over.id) + 1} of ${items.length}` : 'no place');
  const titleOf = (active: { id: string | number }) => items.find((item) => item.id === active.id)?.title ?? 'chart';
  const announcements = {
    onDragStart: ({ active }: Pick<DragEndEvent, 'active'>) => `Picked up ${titleOf(active)}.`,
    onDragOver: ({ active, over }: Pick<DragEndEvent, 'active' | 'over'>) => `${titleOf(active)} is over ${place(over)}.`,
    onDragEnd: ({ active, over }: Pick<DragEndEvent, 'active' | 'over'>) => `${titleOf(active)} was dropped at ${place(over)}.`,
    onDragCancel: ({ active }: Pick<DragEndEvent, 'active'>) => `${titleOf(active)} was put back.`,
  };
  const error = update.error ?? unpin.error ?? refresh.error ?? remove.error;

  return (
    <Page
      title={dashboard.name}
      description={<EditableText value={dashboard.name} text="Rename" label="Dashboard name" max={120} onSave={(name) => update.mutate({ name })} />}
      actions={
        <>
          <ShareDialog dashboardId={id} />
          {items.length > 0 && (
            <ExportMenu size="lg" items={[
              { label: 'Report (.html)', path: `dashboards/${id}/export`, fallback: 'dashboard.html' },
              { label: 'Print or save as PDF', path: `dashboards/${id}/export` },
            ]} />
          )}
          <Button variant="outline" size="lg" disabled={refresh.isPending || items.length === 0} onClick={() => refresh.mutate()}><RefreshCw className={refresh.isPending ? 'animate-spin' : ''} /> Refresh</Button>
          <Button variant="outline" size="icon-lg" aria-label="Delete this dashboard" onClick={() => setDeleting(true)}><Trash2 /></Button>
        </>
      }
    >
      {error && <ErrorAlert message={errorMessage(error)} />}
      {items.length === 0 && <p className={`${PANEL} text-muted-foreground p-8 text-center text-sm`}>Nothing pinned yet. <Link to="/home" className="text-primary underline underline-offset-4">Ask a question</Link> and press Pin under the answer.</p>}
      <DndContext sensors={sensors} accessibility={{ announcements }} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
        <SortableContext items={items.map((item) => item.id)} strategy={rectSortingStrategy}>
          <ul className="grid gap-4 lg:grid-cols-2">
            {items.map((item) => (
              <Tile key={item.id} item={item} onRemove={() => unpin.mutate(item.id)}
                onChange={(change) => arrange(items.map((other) => (other.id === item.id ? { ...other, ...change } : other)))} />
            ))}
          </ul>
        </SortableContext>
      </DndContext>
      <AlertDialog open={deleting} onOpenChange={setDeleting}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete this dashboard?</AlertDialogTitle>
            <AlertDialogDescription>Its pinned charts are removed for good. Your datasets stay.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction variant="destructive" onClick={() => remove.mutate()}>Delete dashboard</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </Page>
  );
}

export function DashboardPage() {
  const { dashboardId = '' } = useParams();
  const dashboard = useDashboard(dashboardId);
  if (dashboard.isPending) return <Skeleton role="status" aria-label="Loading dashboard" className="h-64" />;
  if (dashboard.isError) return <ErrorAlert message={errorMessage(dashboard.error)} />;
  return <Board dashboard={dashboard.data} />;
}
