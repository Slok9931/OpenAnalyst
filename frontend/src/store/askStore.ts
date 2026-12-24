import { create } from 'zustand';
import { createJSONStorage, persist } from 'zustand/middleware';

interface AskState {
  /** The models chosen last, kept so that nobody has to pick them again. */
  providerId: string;
  fallbackId: string;
  /** A question typed on the home page, for the dataset page to ask once. */
  pending: { datasetId: string; question: string } | null;
}

export const useAskStore = create<AskState>()(
  persist((): AskState => ({ providerId: '', fallbackId: '', pending: null }), {
    name: 'openanalyst.ask',
    storage: createJSONStorage(() => localStorage),
    partialize: ({ providerId, fallbackId }) => ({ providerId, fallbackId }),
  }),
);
