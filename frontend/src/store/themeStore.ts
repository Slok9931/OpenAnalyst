import { create } from 'zustand';
import { createJSONStorage, persist } from 'zustand/middleware';

export type Theme = 'light' | 'dark' | 'system';

const systemQuery = () => window.matchMedia?.('(prefers-color-scheme: dark)');
const isDark = (theme: Theme) =>
  theme === 'dark' || (theme === 'system' && Boolean(systemQuery()?.matches));

interface ThemeState {
  theme: Theme;
  dark: boolean;
  setTheme: (theme: Theme) => void;
}

export const useThemeStore = create<ThemeState>()(
  persist(
    (set) => ({
      theme: 'system',
      dark: false,
      setTheme: (theme) => set({ theme, dark: isDark(theme) }),
    }),
    {
      name: 'openanalyst.theme',
      storage: createJSONStorage(() => localStorage),
      partialize: ({ theme }) => ({ theme }),
    },
  ),
);

/** Keep the page's colours in step with the chosen theme and the system setting. */
export function watchTheme(): void {
  const apply = ({ dark }: ThemeState) => {
    document.documentElement.classList.toggle('dark', dark);
    document.documentElement.style.colorScheme = dark ? 'dark' : 'light';
  };
  useThemeStore.subscribe(apply);
  const refresh = () => useThemeStore.getState().setTheme(useThemeStore.getState().theme);
  systemQuery()?.addEventListener('change', refresh);
  refresh();
}
