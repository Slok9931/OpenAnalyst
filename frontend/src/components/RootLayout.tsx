import { Link, NavLink, Outlet } from 'react-router';

import { useUiStore } from '../store/uiStore';

export function RootLayout() {
  const sidebarOpen = useUiStore((state) => state.sidebarOpen);
  const toggleSidebar = useUiStore((state) => state.toggleSidebar);

  return (
    <div className="flex min-h-screen flex-col bg-white text-slate-900">
      <header className="flex items-center gap-3 border-b border-slate-200 px-4 py-3">
        <button
          type="button"
          className="rounded border border-slate-300 px-2 py-1 text-sm hover:bg-slate-100"
          aria-expanded={sidebarOpen}
          aria-controls="sidebar"
          onClick={toggleSidebar}
        >
          Menu
        </button>
        <Link to="/" className="font-semibold">
          OpenAnalyst
        </Link>
      </header>
      <div className="flex flex-1">
        <aside
          id="sidebar"
          hidden={!sidebarOpen}
          className="w-52 shrink-0 border-r border-slate-200 p-4"
        >
          <nav aria-label="Main" className="flex flex-col gap-2 text-sm">
            {['Datasets', 'Chat', 'Settings'].map((label) => (
              <NavLink
                key={label}
                to={`/${label.toLowerCase()}`}
                className={({ isActive }) => (isActive ? 'font-semibold' : 'hover:underline')}
              >
                {label}
              </NavLink>
            ))}
          </nav>
        </aside>
        <main className="min-w-0 flex-1 p-6">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
