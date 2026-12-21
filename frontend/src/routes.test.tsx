import { QueryClientProvider } from '@tanstack/react-query';
import { renderToStaticMarkup } from 'react-dom/server';
import { createMemoryRouter, RouterProvider } from 'react-router';
import { describe, expect, it } from 'vitest';

import { createQueryClient } from './api/queryClient';
import { routes } from './routes';

function renderAt(path: string): string {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  return renderToStaticMarkup(
    <QueryClientProvider client={createQueryClient()}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
}

describe('routes', () => {
  it('renders the home page inside the layout', () => {
    const html = renderAt('/');
    expect(html).toContain('OpenAnalyst');
    expect(html).toContain('Checking the API');
  });

  it('renders the not found page for unknown paths', () => {
    expect(renderAt('/nope')).toContain('Page not found');
  });
});
