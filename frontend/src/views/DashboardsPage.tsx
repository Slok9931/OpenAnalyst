'use client';
import { LayoutDashboard, Plus } from 'lucide-react';
import { type FormEvent, useState } from 'react';

import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';
import { Link } from '@/src/router';

import { errorMessage } from '../api/errors';
import { ErrorAlert, Page, PANEL } from '../components/Page';
import { useCreateDashboard, useDashboards } from '../hooks/useDashboards';

export function DashboardsPage() {
  const dashboards = useDashboards();
  const create = useCreateDashboard();
  const [name, setName] = useState('');

  function submit(event: FormEvent) {
    event.preventDefault();
    create.mutate(name, { onSuccess: () => setName('') });
  }

  return (
    <Page title="Dashboards" description="Collect charts from Chat and Insights, and arrange them the way you like.">
      <form onSubmit={submit} className="flex flex-wrap gap-2">
        <Input aria-label="Name of the new dashboard" placeholder="Name" required maxLength={120} className="bg-card h-10 w-full sm:w-72" value={name} onChange={(event) => setName(event.target.value)} />
        <Button type="submit" size="lg" disabled={create.isPending || !name.trim()}><Plus /> New dashboard</Button>
      </form>
      {create.isError && <ErrorAlert message={errorMessage(create.error)} />}
      {dashboards.isError && <ErrorAlert message={errorMessage(dashboards.error)} />}
      {dashboards.isPending && <Skeleton role="status" aria-label="Loading dashboards" className="h-40" />}
      {dashboards.data?.length === 0 && <p className={`${PANEL} text-muted-foreground p-8 text-center text-sm`}>No dashboards yet. Create one here, or press Pin under an answer in Chat.</p>}
      <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {dashboards.data?.map((d) => (
          <li key={d.id} className={`${PANEL} hover:border-primary relative space-y-2 p-5`}>
            <LayoutDashboard className="text-primary size-5" />
            <Link to={`/dashboards/${d.id}`} className="block truncate font-semibold after:absolute after:inset-0">{d.name}</Link>
            <p className="text-muted-foreground text-sm">{d.item_count} {d.item_count === 1 ? 'chart' : 'charts'}, changed {new Date(d.updated_at).toLocaleDateString()}</p>
          </li>
        ))}
      </ul>
    </Page>
  );
}
