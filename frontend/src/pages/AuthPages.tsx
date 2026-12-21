import { useMutation } from '@tanstack/react-query';
import type { FormEvent } from 'react';
import { Link, useLocation } from 'react-router';

import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardFooter, CardHeader } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';

import { api } from '../api/client';
import { errorMessage } from '../api/errors';
import { ErrorAlert } from '../components/Page';
import { useAuthStore } from '../store/authStore';

function AuthForm({ mode }: { mode: 'login' | 'register' }) {
  const setTokens = useAuthStore((state) => state.setTokens);
  const { state } = useLocation();
  const isLogin = mode === 'login';

  const submit = useMutation({
    mutationFn: async (body: { email: string; password: string }) => {
      // Two calls, because their success codes differ and the types cannot be merged.
      const { data } = isLogin
        ? await api.POST('/api/v1/auth/login', { body })
        : await api.POST('/api/v1/auth/register', { body });
      return data!;
    },
    onSuccess: (data) =>
      setTokens({ accessToken: data.access_token, refreshToken: data.refresh_token }),
  });

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    submit.mutate({ email: String(form.get('email')), password: String(form.get('password')) });
  }

  const title = isLogin ? 'Sign in' : 'Create account';

  return (
    <main className="bg-muted/40 flex min-h-screen items-center justify-center p-4">
      <Card className="w-full max-w-sm">
        <CardHeader>
          <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
          <CardDescription>OpenAnalyst, your AI data analyst.</CardDescription>
        </CardHeader>
        <CardContent>
          <form className="space-y-4" onSubmit={onSubmit}>
            <div className="space-y-2">
              <Label htmlFor="email">Email</Label>
              <Input id="email" name="email" type="email" autoComplete="email" required />
            </div>
            <div className="space-y-2">
              <Label htmlFor="password">Password</Label>
              <Input
                id="password"
                name="password"
                type="password"
                autoComplete={isLogin ? 'current-password' : 'new-password'}
                minLength={8}
                maxLength={72}
                required
              />
            </div>
            {submit.isError && <ErrorAlert message={errorMessage(submit.error)} />}
            <Button type="submit" className="w-full" disabled={submit.isPending}>
              {title}
            </Button>
          </form>
        </CardContent>
        <CardFooter className="justify-center">
          <Button variant="link" asChild>
            <Link to={isLogin ? '/register' : '/login'} state={state}>
              {isLogin ? 'Create an account' : 'I already have an account'}
            </Link>
          </Button>
        </CardFooter>
      </Card>
    </main>
  );
}

// Separate keys, so typed values and errors do not carry over between the two pages.
export const LoginPage = () => <AuthForm key="login" mode="login" />;
export const RegisterPage = () => <AuthForm key="register" mode="register" />;
