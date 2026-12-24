'use client';
import { useSearchParams } from 'next/navigation';

/** Read the address, and change parts of it without loading the page again. An empty value removes one. */
export function useUrlState() {
  const params = useSearchParams();
  function set(changes: Record<string, string | null>, how: 'push' | 'replace' = 'push') {
    const next = new URLSearchParams(window.location.search);
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    const query = next.toString();
    const url = `${window.location.pathname}${query && `?${query}`}`;
    if (how === 'push') window.history.pushState(null, '', url);
    else window.history.replaceState(null, '', url);
  }
  return { params, set };
}
