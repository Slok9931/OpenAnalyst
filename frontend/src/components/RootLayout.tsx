import { ChartColumn, PanelLeft } from 'lucide-react';
import { Link, Outlet } from 'react-router';

import { Button } from '@/components/ui/button';

import { type Theme, useThemeStore } from '../store/themeStore';
import { useUiStore } from '../store/uiStore';
import { Sidebar } from './Sidebar';

export function RootLayout() {
  const { sidebarOpen, toggleSidebar } = useUiStore();
  const { theme, setTheme } = useThemeStore();

  return (
    <div className="flex min-h-screen flex-col">
      <header className="flex h-14 items-center gap-2 border-b px-3">
        <Button
          variant="ghost"
          size="icon"
          aria-label="Menu"
          aria-expanded={sidebarOpen}
          aria-controls="sidebar"
          onClick={toggleSidebar}
        >
          <PanelLeft />
        </Button>
        <Link to="/" className="flex items-center gap-2 font-semibold">
          <ChartColumn className="size-5" />
          OpenAnalyst
        </Link>
        <select
          aria-label="Theme"
          className="border-input bg-background ml-auto h-8 rounded-md border px-2 text-sm"
          value={theme}
          onChange={(event) => setTheme(event.target.value as Theme)}
        >
          <option value="light">Light</option>
          <option value="dark">Dark</option>
          <option value="system">System</option>
        </select>
      </header>
      <div className="flex flex-1">
        <Sidebar />
        <main className="min-w-0 flex-1 p-4 sm:p-8">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
