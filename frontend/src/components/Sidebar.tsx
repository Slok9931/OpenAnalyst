import { Database, FileSpreadsheet, MessageSquare, Settings } from 'lucide-react';
import { useEffect } from 'react';
import { NavLink } from 'react-router';

import { cn } from '@/lib/utils';

import { useDatasets } from '../hooks/useDatasets';
import { isDesktop, useUiStore } from '../store/uiStore';

const NAV = [
  { to: '/datasets', label: 'Datasets', icon: Database },
  { to: '/chat', label: 'Chat', icon: MessageSquare },
  { to: '/settings', label: 'Settings', icon: Settings },
];

const link = ({ isActive }: { isActive: boolean }) =>
  cn(
    'hover:bg-accent flex items-center gap-2 rounded-md px-3 py-2 text-sm',
    isActive && 'bg-accent text-accent-foreground font-medium',
  );

export function Sidebar() {
  const { sidebarOpen, closeSidebar } = useUiStore();
  const datasets = useDatasets();
  // On small screens the sidebar covers the page, so it closes after a choice.
  const closeIfSmall = () => {
    if (!isDesktop()) closeSidebar();
  };

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !isDesktop()) closeSidebar();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [closeSidebar]);

  return (
    <>
      {sidebarOpen && (
        <button
          type="button"
          aria-label="Close menu"
          className="fixed inset-x-0 top-14 bottom-0 z-10 bg-black/50 md:hidden"
          onClick={closeSidebar}
        />
      )}
      <aside
        id="sidebar"
        hidden={!sidebarOpen}
        className="bg-card fixed top-14 bottom-0 left-0 z-20 w-64 overflow-y-auto border-r p-3 md:static md:w-56 md:shrink-0"
      >
        <nav aria-label="Main" className="space-y-4" onClick={closeIfSmall}>
          <div className="space-y-1">
            {NAV.map(({ to, label, icon: Icon }) => (
              <NavLink key={to} to={to} end className={link}>
                <Icon className="size-4" />
                {label}
              </NavLink>
            ))}
          </div>
          <div className="space-y-1">
            <h2 className="text-muted-foreground px-3 text-xs font-medium">
              Your datasets
            </h2>
            {datasets.data?.items.map((dataset) => (
              <NavLink key={dataset.id} to={`/datasets/${dataset.id}`} className={link}>
                <FileSpreadsheet className="text-muted-foreground size-4 shrink-0" />
                <span className="truncate">{dataset.name}</span>
              </NavLink>
            ))}
            {datasets.data?.total === 0 && <p className="px-3 text-sm">Nothing uploaded yet.</p>}
            {datasets.isError && <p className="px-3 text-sm">Could not load datasets.</p>}
          </div>
          <div className="space-y-1">
            <h2 className="text-muted-foreground px-3 text-xs font-medium">
              Conversations
            </h2>
            <p className="px-3 text-sm">None yet. Chat is not available yet.</p>
          </div>
        </nav>
      </aside>
    </>
  );
}
