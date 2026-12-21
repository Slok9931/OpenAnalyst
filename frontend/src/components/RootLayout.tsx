import { ChartColumn, Database, MessageSquare, PanelLeft, Settings } from 'lucide-react';
import { Link, NavLink, Outlet } from 'react-router';

import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';

import { useUiStore } from '../store/uiStore';

const NAV = [
  { to: '/datasets', label: 'Datasets', icon: Database },
  { to: '/chat', label: 'Chat', icon: MessageSquare },
  { to: '/settings', label: 'Settings', icon: Settings },
];

export function RootLayout() {
  const sidebarOpen = useUiStore((state) => state.sidebarOpen);
  const toggleSidebar = useUiStore((state) => state.toggleSidebar);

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
      </header>
      <div className="flex flex-1">
        <aside id="sidebar" hidden={!sidebarOpen} className="bg-muted/40 w-48 shrink-0 border-r p-3">
          <nav aria-label="Main" className="flex flex-col gap-1">
            {NAV.map(({ to, label, icon: Icon }) => (
              <NavLink key={to} to={to}>
                {({ isActive }) => (
                  <span
                    className={cn(
                      'hover:bg-accent flex items-center gap-2 rounded-md px-3 py-2 text-sm',
                      isActive && 'bg-accent font-medium',
                    )}
                  >
                    <Icon className="size-4" />
                    {label}
                  </span>
                )}
              </NavLink>
            ))}
          </nav>
        </aside>
        <main className="min-w-0 flex-1 p-4 sm:p-8">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
