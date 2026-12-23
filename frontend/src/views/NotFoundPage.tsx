'use client';
import { Link } from '@/src/router';

import { Button, buttonVariants } from '@/components/ui/button';

import { Page } from '../components/Page';

export function NotFoundPage() {
  return (
    <Page title="Page not found">
      <Link to="/" className={buttonVariants({})}>Back to home</Link>
    </Page>
  );
}
