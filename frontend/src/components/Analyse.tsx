'use client';
import { useDatasetProfile } from '../hooks/useDatasets';
import { errorMessage } from '../api/errors';
import { Forecast } from './Forecast';
import { ErrorAlert } from './Page';
import { StatTest } from './StatTest';

import { Skeleton } from '@/components/ui/skeleton';

export default function Analyse({ datasetId }: { datasetId: string }) {
  const profile = useDatasetProfile(datasetId);
  if (profile.isPending) return <Skeleton role="status" aria-label="Loading columns" className="h-64" />;
  if (profile.isError) return <ErrorAlert message={errorMessage(profile.error)} />;
  return (
    <div className="space-y-6">
      <StatTest datasetId={datasetId} columns={profile.data.columns} />
      <Forecast datasetId={datasetId} columns={profile.data.columns} />
    </div>
  );
}
