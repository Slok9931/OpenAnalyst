import { useQuery } from '@tanstack/react-query';

const API_URL = import.meta.env.VITE_API_URL ?? 'http://localhost:8000';

interface Health {
  status: string;
  name: string;
}

async function fetchHealth(signal: AbortSignal): Promise<Health> {
  const response = await fetch(`${API_URL}/api/v1/health`, { signal });
  if (!response.ok) throw new Error(`Health check failed (${response.status})`);
  return (await response.json()) as Health;
}

export function useHealth() {
  return useQuery({ queryKey: ['health'], queryFn: ({ signal }) => fetchHealth(signal) });
}
