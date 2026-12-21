import { MessageSquare } from 'lucide-react';

import { Card, CardContent } from '@/components/ui/card';

import { Page } from '../components/Page';

export function ChatPage() {
  return (
    <Page title="Chat">
      <Card>
        <CardContent className="text-muted-foreground flex flex-col items-center gap-3 py-8">
          <MessageSquare className="size-8" />
          <p>Asking questions about your data is not available yet.</p>
        </CardContent>
      </Card>
    </Page>
  );
}
