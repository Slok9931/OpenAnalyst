import { useHealth } from '../hooks/useHealth';

export function HomePage() {
  const health = useHealth();

  return (
    <section className="space-y-3">
      <h1 className="text-2xl font-bold">OpenAnalyst</h1>
      <p>Your open, bring-your-own-key AI data analyst.</p>
      <p role="status" className="text-sm text-slate-600">
        {health.isPending && 'Checking the API…'}
        {health.isError && 'Cannot reach the API. Is the backend running?'}
        {health.isSuccess && `API status: ${health.data.status}`}
      </p>
    </section>
  );
}
