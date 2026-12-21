import { Link } from 'react-router';

import { errorMessage } from '../api/errors';
import { UploadDropzone } from '../components/UploadDropzone';
import { useDatasets } from '../hooks/useDatasets';

export function DatasetsPage() {
  const datasets = useDatasets();

  return (
    <section className="space-y-3">
      <h1 className="text-2xl font-bold">Datasets</h1>
      <UploadDropzone />
      {datasets.isPending && <p role="status">Loading…</p>}
      {datasets.isError && <p role="alert">{errorMessage(datasets.error)}</p>}
      {datasets.data?.total === 0 && <p>No datasets yet.</p>}
      <ul className="divide-y divide-slate-200">
        {datasets.data?.items.map((dataset) => (
          <li key={dataset.id} className="py-2">
            <Link to={`/datasets/${dataset.id}`} className="font-medium underline">
              {dataset.name}
            </Link>
            <p className="text-sm text-slate-600">
              {dataset.original_filename} · {dataset.row_count.toLocaleString()} rows ·{' '}
              {dataset.column_count} columns
            </p>
          </li>
        ))}
      </ul>
      {datasets.data && datasets.data.total > datasets.data.items.length && (
        <p className="text-sm">
          Showing {datasets.data.items.length} of {datasets.data.total}.
        </p>
      )}
    </section>
  );
}
