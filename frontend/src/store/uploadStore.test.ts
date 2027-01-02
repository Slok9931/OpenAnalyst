import { QueryClient } from '@tanstack/react-query';
import { beforeEach, describe, expect, it } from 'vitest';

import { useUploadStore } from './uploadStore';

describe('uploadStore', () => {
  beforeEach(() => {
    useUploadStore.setState({ uploads: [] });
  });

  it('queues gzip-compressed CSV files but rejects other gzip files', () => {
    const files = ['orders.CSV.GZ', 'notes.txt.gz'].map((name) => new File([], name));
    useUploadStore.getState().addFiles(files, new QueryClient());
    const [csv, other] = useUploadStore.getState().uploads;
    useUploadStore.getState().dismiss(csv.id);
    expect(csv.status).toBe('queued');
    expect(other.status).toBe('error');
  });

  it('shows supported file types for an unsupported file', () => {
    const file = new File(['test'], 'document.pdf');
    const queryClient = new QueryClient();

    useUploadStore.getState().addFiles([file], queryClient);

    const upload = useUploadStore.getState().uploads[0];

    expect(upload.status).toBe('error');
    expect(upload.error).toBe(
      "This file type isn't supported. Use CSV (including .csv.gz), TSV, Excel, JSON or Parquet."
    );
  });
});
