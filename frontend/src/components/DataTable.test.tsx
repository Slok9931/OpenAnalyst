// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';

import { DataTable } from './DataTable';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it('pages through rows and renders only those in view', async () => {
  // jsdom has no layout, so give the scroll area a size.
  vi.spyOn(Element.prototype, 'clientHeight', 'get').mockReturnValue(400);
  vi.spyOn(Element.prototype, 'clientWidth', 'get').mockReturnValue(800);
  vi.stubGlobal('fetch', async (request: Request) => {
    const offset = Number(new URL(request.url).searchParams.get('offset'));
    const rows = Array.from({ length: 50 }, (_, i) => ({ city: `city-${offset + i}` }));
    const body = { columns: [{ name: 'city', dtype: 'VARCHAR' }], rows, offset, total_rows: 120 };
    return new Response(JSON.stringify(body));
  });
  render(
    <QueryClientProvider client={new QueryClient()}>
      <DataTable datasetId="1" />
    </QueryClientProvider>,
  );

  expect(await screen.findByText('city-0')).toBeTruthy();
  expect(screen.queryByText('city-49')).toBeNull();
  expect(screen.getByText('Page 1 of 3')).toBeTruthy();

  fireEvent.click(screen.getByRole('button', { name: 'Next page' }));

  expect(await screen.findByText('city-50')).toBeTruthy();
  expect(screen.getByText('Rows 51–100 of 120')).toBeTruthy();
});
