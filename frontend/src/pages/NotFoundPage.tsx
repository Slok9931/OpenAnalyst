import { Link } from 'react-router';

import { Button } from '@/components/ui/button';

import { Page } from '../components/Page';

export function NotFoundPage() {
  return (
    <Page title="Page not found">
      <Button asChild>
        <Link to="/">Back to home</Link>
      </Button>
    </Page>
  );
}
