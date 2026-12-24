'use client';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Copy, Share2 } from 'lucide-react';
import { useState } from 'react';

import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { NativeSelect } from '@/components/ui/native-select';

import { api } from '../api/client';
import { errorMessage } from '../api/errors';
import { useLimits } from '../hooks/useBilling';
import { ErrorAlert } from './Page';
import { UpgradeNotice } from './UpgradeNotice';

const EXPIRY = [[1, '1 day'], [7, '7 days'], [30, '30 days'], [90, '90 days']] as const;

export function ShareDialog({ dashboardId }: { dashboardId: string }) {
  const queryClient = useQueryClient();
  const canShare = useLimits()?.sharing ?? true;
  const [open, setOpen] = useState(false);
  const [days, setDays] = useState(7);
  const [copied, setCopied] = useState(false);
  const path = { dashboard_id: dashboardId };
  const queryKey = ['shares', dashboardId];
  const onSuccess = () => queryClient.invalidateQueries({ queryKey });

  const links = useQuery({
    queryKey, enabled: open,
    queryFn: async ({ signal }) => (await api.GET('/api/v1/dashboards/{dashboard_id}/shares', { params: { path }, signal })).data!.items,
  });
  const create = useMutation({
    mutationFn: async () => (await api.POST('/api/v1/dashboards/{dashboard_id}/shares', { params: { path }, body: { expires_in_days: days } })).data!,
    onMutate: () => setCopied(false),
    onSuccess,
  });
  const revoke = useMutation({
    mutationFn: (id: string) => api.DELETE('/api/v1/dashboards/{dashboard_id}/shares/{share_id}', { params: { path: { ...path, share_id: id } } }),
    onSuccess: (_, id) => { if (create.data?.id === id) create.reset(); return onSuccess(); },
  });
  const url = create.data && `${window.location.origin}${process.env.NEXT_PUBLIC_BASE_PATH ?? ''}/shared#${create.data.token}`;
  const error = links.error ?? create.error ?? revoke.error;

  return (
    <Dialog open={open} onOpenChange={(next) => { setOpen(next); if (!next) create.reset(); }}>
      <DialogTrigger render={<Button variant="outline" size="lg" />}><Share2 /> Share</DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Share this dashboard</DialogTitle>
          <DialogDescription>Anyone with the link can see the charts, their notes and the figures behind them, including later changes. They cannot see the SQL, your files or your chats.</DialogDescription>
        </DialogHeader>
        {error && <ErrorAlert message={errorMessage(error)} />}
        {!canShare && <UpgradeNotice>Share links are part of Pro.</UpgradeNotice>}
        {canShare && <div className="flex flex-wrap items-end gap-2">
          <label className="text-sm font-medium">Link works for
            <NativeSelect className="mt-1" value={days} onChange={(event) => setDays(Number(event.target.value))}>
              {EXPIRY.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </NativeSelect>
          </label>
          <Button disabled={create.isPending} onClick={() => create.mutate()}>Create link</Button>
        </div>}
        {url && (
          <div className="space-y-1">
            <div className="flex gap-2">
              <Input readOnly aria-label="Link" value={url} onFocus={(event) => event.target.select()} />
              <Button variant="outline" onClick={() => void navigator.clipboard.writeText(url).then(() => setCopied(true))}><Copy /> {copied ? 'Copied' : 'Copy'}</Button>
            </div>
            <p className="text-muted-foreground text-xs">Copy it now. It is not shown again.</p>
          </div>
        )}
        {links.data && links.data.length > 0 && (
          <section className="space-y-2">
            <h3 className="text-sm font-semibold">Links that work now</h3>
            <ul className="divide-y rounded-lg border">
              {links.data.map((link) => (
                <li key={link.id} className="flex items-center justify-between gap-2 px-3 py-2 text-sm">
                  <span>Created {new Date(link.created_at).toLocaleDateString()}, ends {new Date(link.expires_at).toLocaleDateString()}</span>
                  <Button variant="ghost" size="sm" disabled={revoke.isPending} onClick={() => revoke.mutate(link.id)}>Revoke</Button>
                </li>
              ))}
            </ul>
          </section>
        )}
      </DialogContent>
    </Dialog>
  );
}
