import { create } from 'zustand';

export const isDesktop = () => window.matchMedia?.('(min-width: 768px)').matches ?? true;

interface UiState {
  sidebarOpen: boolean;
  toggleSidebar: () => void;
  closeSidebar: () => void;
}

// UI state only. Data from the API belongs in TanStack Query.
export const useUiStore = create<UiState>()((set) => ({
  // Small screens start with the sidebar closed.
  sidebarOpen: typeof window === 'undefined' || isDesktop(),
  toggleSidebar: () => set((state) => ({ sidebarOpen: !state.sidebarOpen })),
  closeSidebar: () => set({ sidebarOpen: false }),
}));
