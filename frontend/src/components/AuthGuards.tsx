import { Navigate, Outlet, useLocation } from 'react-router';

import { LandingPage } from '../pages/LandingPage';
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

/** The public landing page at "/". Signed-in users go straight to their datasets. */
export function Home() {
  const signedIn = useAuthStore((state) => state.tokens !== null);

  return signedIn ? <Navigate to="/datasets" replace /> : <LandingPage />;
}
