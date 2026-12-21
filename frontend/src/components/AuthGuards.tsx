import { Navigate, Outlet, useLocation } from 'react-router';

import { useAuthStore } from '../store/authStore';

export function RequireAuth() {
  const signedIn = useAuthStore((state) => state.tokens !== null);
  const { pathname } = useLocation();

  return signedIn ? <Outlet /> : <Navigate to="/login" replace state={{ from: pathname }} />;
}

/** Login and register. Signing in redirects from here to the page first asked for. */
export function PublicOnly() {
  const signedIn = useAuthStore((state) => state.tokens !== null);
  const from = (useLocation().state as { from?: string } | null)?.from ?? '/datasets';

  return signedIn ? <Navigate to={from} replace /> : <Outlet />;
}
