import { QueryClient } from '@tanstack/react-query';
import { beforeEach, describe, expect, it } from 'vitest';

import { useUploadStore } from './uploadStore';

describe('uploadStore', () => {
  beforeEach(() => {
    useUploadStore.setState({ uploads: [] });
  });

  it('shows supported file types for an unsupported file', () => {
    const file = new File(['test'], 'document.pdf');
    const queryClient = new QueryClient();

    useUploadStore.getState().addFiles([file], queryClient);

    const upload = useUploadStore.getState().uploads[0];

    expect(upload.status).toBe('error');
    expect(upload.error).toBe(
      "This file type isn't supported. Use CSV, TSV, Excel, JSON or Parquet."
    );
  });
});