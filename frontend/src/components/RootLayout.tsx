import { Monitor, Moon, PanelLeft, Sun } from 'lucide-react';
import { Outlet } from 'react-router';

import { Button } from '@/components/ui/button';

import { type Theme, useThemeStore } from '../store/themeStore';
import { useUiStore } from '../store/uiStore';
import { Brand } from './Brand';
import { Sidebar } from './Sidebar';

export function RootLayout() {
  const { sidebarOpen, toggleSidebar } = useUiStore();
  const { theme, setTheme } = useThemeStore();

  return (
    <div className="flex min-h-screen flex-col">
      <header className="flex h-14 items-center gap-2 bg-card border-b px-3">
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
        <Brand />
        <span className="text-muted-foreground ml-auto" aria-hidden="true">
          {theme === 'dark' ? <Moon className="size-4" /> : theme === 'light' ? <Sun className="size-4" /> : <Monitor className="size-4" />}
        </span>
        <select
          aria-label="Theme"
          className="border-input bg-card h-8 rounded-md border px-2 text-sm"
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
        <main className="min-w-0 flex-1 p-4 sm:p-8 lg:px-10">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
