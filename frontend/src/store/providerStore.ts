import { create } from 'zustand';
import { createJSONStorage, persist } from 'zustand/middleware';

export interface LocalProvider {
  id: string;
  name: string;
  provider: string;
  model: string;
  apiKey: string | null;
  baseUrl: string | null;
}

interface ProviderState {
  items: LocalProvider[];
  add: (item: Omit<LocalProvider, 'id'>) => void;
  remove: (id: string) => void;
}

// Used only when the server's KEY_STORAGE_MODE is "browser". Cleared on sign out.
export const useProviderStore = create<ProviderState>()(
  persist(
    (set) => ({
      items: [],
      add: (item) =>
        set(({ items }) => ({ items: [...items, { ...item, id: crypto.randomUUID() }] })),
      remove: (id) => set(({ items }) => ({ items: items.filter((item) => item.id !== id) })),
    }),
    { name: 'openanalyst.providers', storage: createJSONStorage(() => localStorage) },
  ),
);
