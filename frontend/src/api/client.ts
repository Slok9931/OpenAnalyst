import createClient from 'openapi-fetch';

import { authFetch } from './authFetch';
import { API_URL } from './config';
import type { components, paths } from './schema';

export type Schemas = components['schemas'];

// Failed requests throw ApiError, so callers only need to handle `data`.
export const api = createClient<paths>({ baseUrl: API_URL, fetch: authFetch });
