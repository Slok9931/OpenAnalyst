import { QueryClientProvider } from '@tanstack/react-query';
import React from 'react';
import { createRoot } from 'react-dom/client';
import { createBrowserRouter, RouterProvider } from 'react-router';

import { createQueryClient } from './api/queryClient';
import './index.css';
import { routes } from './routes';
import { watchSession } from './session';
import { watchTheme } from './store/themeStore';

const queryClient = createQueryClient();
const router = createBrowserRouter(routes);
watchSession(queryClient);
watchTheme();

createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </React.StrictMode>,
);
