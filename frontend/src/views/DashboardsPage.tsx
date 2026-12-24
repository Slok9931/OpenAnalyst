'use client';
import { Plus } from 'lucide-react';
import { type FormEvent, useState } from 'react';

import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';

import { errorMessage, needsUpgrade } from '../api/errors';
import { DashboardCard } from '../components/DashboardCard';
import { ErrorAlert, Page, PANEL } from '../components/Page';
import { UpgradeNotice } from '../components/UpgradeNotice';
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
    <Page
      title="Dashboards"
      description="Charts you pinned from answers and insights."
      actions={
        <form onSubmit={submit} className="flex w-full gap-2 sm:w-auto">
          <Input aria-label="Name of the new dashboard" placeholder="Name of a new dashboard" required maxLength={120} className="bg-card h-9 min-w-0 flex-1 sm:w-64" value={name} onChange={(event) => setName(event.target.value)} />
          <Button type="submit" size="lg" disabled={create.isPending || !name.trim()}><Plus /> Create</Button>
        </form>
      }
    >
      {create.isError && (needsUpgrade(create.error) ? <UpgradeNotice>{errorMessage(create.error)}</UpgradeNotice> : <ErrorAlert message={errorMessage(create.error)} />)}
      {dashboards.isError && <ErrorAlert message={errorMessage(dashboards.error)} />}
      {dashboards.isPending && <Skeleton role="status" aria-label="Loading dashboards" className="h-40" />}
      {dashboards.data?.length === 0 && <p className={`${PANEL} text-muted-foreground p-8 text-center text-sm`}>No dashboards yet. Create one here, or press Pin under an answer.</p>}
      <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">{dashboards.data?.map((d) => <DashboardCard key={d.id} dashboard={d} />)}</ul>
    </Page>
  );
}
