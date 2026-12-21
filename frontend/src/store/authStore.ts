import { create } from 'zustand';
import { createJSONStorage, persist } from 'zustand/middleware';

export interface Tokens {
  accessToken: string;
  refreshToken: string;
}

interface AuthState {
  tokens: Tokens | null;
  setTokens: (tokens: Tokens) => void;
  clearTokens: () => void;
}

// Kept in localStorage so a reload stays signed in. Any script on the page can read it,
// so never render untrusted HTML.
export const useAuthStore = create<AuthState>()(
  persist(
    (set) => ({
      tokens: null,
      setTokens: (tokens) => set({ tokens }),
      clearTokens: () => set({ tokens: null }),
    }),
    { name: 'openanalyst.auth', storage: createJSONStorage(() => localStorage) },
  ),
);
