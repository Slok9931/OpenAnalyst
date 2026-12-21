import { useParams } from 'react-router';

import { errorMessage } from '../api/errors';
import { useDataset } from '../hooks/useDatasets';

export function DatasetDetailPage() {
  const { datasetId = '' } = useParams();
  const dataset = useDataset(datasetId);

  if (dataset.isPending) return <p role="status">Loading…</p>;
  if (dataset.isError) return <p role="alert">{errorMessage(dataset.error)}</p>;

  return (
    <section className="space-y-3">
      <h1 className="text-2xl font-bold">{dataset.data.name}</h1>
      <p>
        {dataset.data.original_filename} · {dataset.data.row_count.toLocaleString()} rows ·{' '}
        {dataset.data.column_count} columns
      </p>
      <p className="text-sm text-slate-600">Data preview and profile charts are coming soon.</p>
    </section>
  );
}
