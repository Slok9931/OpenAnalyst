import { create } from 'zustand';

export interface Tokens {
  /** Empty after a reload, until the session cookie has been used to get a new one. */
  accessToken: string;
}

interface AuthState {
  tokens: Tokens | null;
  /** After signing in. Renewing a session only changes the access token. */
  signIn: (accessToken: string) => void;
  renew: (accessToken: string) => void;
  clearTokens: () => void;
}

/**
 * Says that somebody is signed in, and nothing more: the value is random, and new for each sign-in.
 * The session itself is a cookie that scripts cannot read, and the access token stays in memory.
 */
export const SESSION_MARK = 'openanalyst.session';

function mark(value?: string | null): string | null {
  try {
    if (value === null) localStorage.removeItem(SESSION_MARK);
    else if (value) localStorage.setItem(SESSION_MARK, value);
    localStorage.removeItem('openanalyst.auth'); // Older versions kept the tokens here.
    return localStorage.getItem(SESSION_MARK);
  } catch {
    return null; // On the server, or storage is blocked: a reload then asks to sign in.
  }
}

export const useAuthStore = create<AuthState>()((set) => ({
  tokens: mark() ? { accessToken: '' } : null,
  signIn: (accessToken) => {
    // Not randomUUID, which browsers offer on HTTPS and localhost only.
    mark(Array.from(crypto.getRandomValues(new Uint32Array(4)), (n) => n.toString(36)).join('-'));
    set({ tokens: { accessToken } });
  },
  renew: (accessToken) => set({ tokens: { accessToken } }),
  clearTokens: () => {
    mark(null);
    set({ tokens: null });
  },
}));
