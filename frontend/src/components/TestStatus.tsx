'use client';
import { Badge } from '@/components/ui/badge';

import { errorMessage } from '../api/errors';
import type { useConnectionTest } from '../hooks/useProviders';

export function TestStatus({ test }: { test: ReturnType<typeof useConnectionTest> }) {
  const failure = test.isError
    ? errorMessage(test.error)
    : test.data && !test.data.ok
      ? (test.data.error?.message ?? 'The test failed')
      : null;

  return (
    <div role="status" className="text-sm">
      {test.isPending && <Badge variant="secondary">Testing…</Badge>}
      {test.data?.ok && <Badge>Connected in {test.data.latency_ms} ms</Badge>}
      {failure && <p className="text-destructive">{failure}</p>}
    </div>
  );
}
