import createClient from 'openapi-fetch';

import { authFetch } from './authFetch';
import { API_URL } from './config';
import type { components, paths } from './schema';

export type Schemas = components['schemas'];

// Failed requests throw ApiError, so callers only need to handle `data`.
export const api = createClient<paths>({ baseUrl: API_URL, fetch: authFetch });

export async function uploadDataset(file: File) {
  const { data } = await api.POST('/api/v1/datasets', {
    // The schema types a file as a string; the real body is multipart form data.
    body: { file: file as unknown as string },
    bodySerializer: () => {
      const form = new FormData();
      form.append('file', file);
      return form;
    },
  });
  return data!;
}
