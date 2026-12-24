'use client';
import { useMutation } from '@tanstack/react-query';
import { Trash2 } from 'lucide-react';
import { type FormEvent, useState } from 'react';

import { AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger } from '@/components/ui/alert-dialog';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';

import { api } from '../api/client';
import { errorMessage } from '../api/errors';
import { useBilling } from '../hooks/useBilling';
import { useAuthStore } from '../store/authStore';
import { ErrorAlert } from './Page';

export function DeleteAccount({ email }: { email: string }) {
  const [password, setPassword] = useState('');
  const paid = useBilling().data;
  const remove = useMutation({
    mutationFn: () => api.POST('/api/v1/auth/delete-account', { body: { password } }),
    onSuccess: () => useAuthStore.getState().clearTokens(), // Also clears the keys saved in this browser.
  });

  return (
    <div className="flex flex-wrap items-center justify-between gap-4 p-6">
      <div className="min-w-0 flex-1 basis-64">
        <h2 className="font-semibold">Delete account</h2>
        <p className="text-muted-foreground text-sm">Removes your datasets, conversations, dashboards and share links for good.</p>
      </div>
      <AlertDialog onOpenChange={() => { setPassword(''); remove.reset(); }}>
        <AlertDialogTrigger render={<Button variant="outline" size="lg" className="text-destructive" />}><Trash2 /> Delete account</AlertDialogTrigger>
        <AlertDialogContent>
          <form className="contents" onSubmit={(event: FormEvent) => { event.preventDefault(); remove.mutate(); }}>
            <AlertDialogHeader>
              <AlertDialogTitle>Delete {email}?</AlertDialogTitle>
              <AlertDialogDescription>
                Everything in this account is removed for good, and share links stop working. This cannot be undone.
                {paid?.enabled && paid.plan === 'pro' && ' The days left on your Pro plan are lost.'}
              </AlertDialogDescription>
            </AlertDialogHeader>
            {remove.isError && <ErrorAlert message={errorMessage(remove.error)} />}
            <label className="text-sm font-medium">Your password
              <Input className="mt-1" type="password" autoComplete="current-password" required maxLength={72} value={password} onChange={(event) => setPassword(event.target.value)} />
            </label>
            <AlertDialogFooter>
              <AlertDialogCancel type="button">Cancel</AlertDialogCancel>
              <Button type="submit" variant="destructive" disabled={remove.isPending || !password}>Delete everything</Button>
            </AlertDialogFooter>
          </form>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
