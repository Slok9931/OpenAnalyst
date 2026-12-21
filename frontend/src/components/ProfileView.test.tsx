// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';

import type { EChartProps } from './EChart';
import ProfileView from './ProfileView';

// jsdom has no canvas, so only the chart's description is rendered.
vi.mock('./EChart', () => ({
  EChart: ({ label }: EChartProps) => <div role="img" aria-label={label} />,
}));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it('draws each kind of chart from the profile and chart data', async () => {
  const profile = {
    columns: [
      {
        name: 'city',
        semantic_type: 'category',
        null_count: 1,
        null_pct: 10,
        top_values: [{ value: 'Patna', count: 6 }],
      },
    ],
  };
  const charts = {
    histograms: [{ name: 'age', bins: [{ start: 1, end: 9, count: 3 }] }],
    correlation: { columns: ['age', 'pay'], matrix: [[1, 0.5], [0.5, 1]] },
    omitted_columns: 0,
  };
  vi.stubGlobal('fetch', async (request: Request) =>
    new Response(JSON.stringify(request.url.endsWith('/charts') ? charts : profile)),
  );
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ProfileView datasetId="1" />
    </QueryClientProvider>,
  );

  for (const name of [/Missing values: city 10%/, /age: values from 1 to 9/, /city: Patna/]) {
    expect(await screen.findByRole('img', { name })).toBeTruthy();
  }
  expect(screen.getByRole('img', { name: /Correlation heatmap of age, pay/ })).toBeTruthy();
});
