'use client';
import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';

import { watchErrors } from './api/report';
import { watchSession } from './session';

/** Renders in the browser only, because the session lives in localStorage. */
export function ClientGate({ children }: { children: React.ReactNode }) {
  const queryClient = useQueryClient();
  const [ready, setReady] = useState(false);
  useEffect(() => {
    watchSession(queryClient);
    watchErrors();
    setReady(true);
  }, [queryClient]);
  return ready ? children : null;
}
