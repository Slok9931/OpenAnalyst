'use client';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Check, Pin, Plus } from 'lucide-react';
import { useState } from 'react';

import { Button } from '@/components/ui/button';
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu';
import { Link } from '@/src/router';

import { api, type Schemas } from '../api/client';
import { errorMessage } from '../api/errors';
import { useDashboards } from '../hooks/useDashboards';

/** Pin a query to a dashboard. The server runs it again there, so only the SQL is sent. */
export function PinButton({ item }: { item: Schemas['DashboardItemCreate'] }) {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const dashboards = useDashboards(open);
  const pin = useMutation({
    mutationFn: async (dashboardId: string | null) => {
      const id = dashboardId ?? (await api.POST('/api/v1/dashboards', { body: { name: 'My dashboard' } })).data!.id;
      const params = { path: { dashboard_id: id } };
      const body = { ...item, title: item.title.slice(0, 300), note: item.note?.slice(0, 5000) };
      return (await api.POST('/api/v1/dashboards/{dashboard_id}/items', { params, body })).data!;
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: ['dashboards'] }),
  });

  return (
    <div className="flex flex-wrap items-center gap-2">
      <DropdownMenu open={open} onOpenChange={setOpen}>
        <DropdownMenuTrigger render={<Button variant="outline" size="sm" disabled={pin.isPending} />}><Pin /> {pin.isPending ? 'Pinning…' : 'Pin'}</DropdownMenuTrigger>
        <DropdownMenuContent className="w-auto max-w-72">
          {dashboards.data?.map((d) => <DropdownMenuItem key={d.id} onClick={() => pin.mutate(d.id)}><span className="truncate">{d.name}</span></DropdownMenuItem>)}
          <DropdownMenuItem onClick={() => pin.mutate(null)}><Plus /> New dashboard</DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      {pin.data && !pin.isPending && (
        <p role="status" className="text-muted-foreground flex items-center gap-1 text-sm">
          <Check className="size-4" /> Pinned to <Link to={`/dashboards/${pin.data.id}`} className="text-primary font-medium underline underline-offset-4">{pin.data.name}</Link>
        </p>
      )}
      {pin.isError && <p role="alert" className="text-destructive text-sm">{errorMessage(pin.error)}</p>}
    </div>
  );
}
