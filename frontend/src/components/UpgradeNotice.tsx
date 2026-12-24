import { Sparkles } from 'lucide-react';
import type { ReactNode } from 'react';

import { buttonVariants } from '@/components/ui/button';
import { Link } from '@/src/router';

export const PLAN_PATH = '/settings?tab=plan';

/** Shown in place of something the Free plan does not include. */
export function UpgradeNotice({ children }: { children: ReactNode }) {
  return (
    <div className="bg-accent text-accent-foreground flex flex-wrap items-center gap-3 rounded-lg p-4 text-sm">
      <Sparkles className="size-4 shrink-0" />
      <p className="min-w-0 flex-1 basis-48">{children}</p>
      <Link to={PLAN_PATH} className={buttonVariants({ size: 'sm' })}>See plans</Link>
    </div>
  );
}
