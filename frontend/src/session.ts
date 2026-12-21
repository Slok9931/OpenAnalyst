import type { QueryClient } from '@tanstack/react-query';

import { useAuthStore } from './store/authStore';
import { useProviderStore } from './store/providerStore';
import { useUploadStore } from './store/uploadStore';

export function watchSession(queryClient: QueryClient): void {
  // Drop cached data on sign out, so the next user never sees it.
  useAuthStore.subscribe((state, previous) => {
    if (previous.tokens && !state.tokens) {
      queryClient.clear();
      useUploadStore.setState({ uploads: [] });
      useProviderStore.setState({ items: [] });
    }
  });
  // Follow sign in and sign out done in other tabs.
  window.addEventListener('storage', (event) => {
    if (event.key === 'openanalyst.auth') void useAuthStore.persist.rehydrate();
    if (event.key === 'openanalyst.providers') void useProviderStore.persist.rehydrate();
  });
}
