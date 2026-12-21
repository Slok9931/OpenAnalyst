import { useMutation } from '@tanstack/react-query';
import type { FormEvent } from 'react';
import { Link, useLocation } from 'react-router';

import { api } from '../api/client';
import { errorMessage } from '../api/errors';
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
  const input = 'mt-1 w-full rounded border border-slate-300 px-3 py-2';

  return (
    <main className="mx-auto max-w-sm space-y-4 p-6">
      <h1 className="text-2xl font-bold">{title}</h1>
      <form className="space-y-3" onSubmit={onSubmit}>
        <label className="block text-sm">
          Email
          <input className={input} name="email" type="email" autoComplete="email" required />
        </label>
        <label className="block text-sm">
          Password
          <input
            className={input}
            name="password"
            type="password"
            autoComplete={isLogin ? 'current-password' : 'new-password'}
            minLength={8}
            maxLength={72}
            required
          />
        </label>
        {submit.isError && (
          <p role="alert" className="text-sm text-red-700">
            {errorMessage(submit.error)}
          </p>
        )}
        <button
          type="submit"
          disabled={submit.isPending}
          className="w-full rounded bg-slate-900 px-3 py-2 text-white disabled:opacity-50"
        >
          {title}
        </button>
      </form>
      <Link to={isLogin ? '/register' : '/login'} state={state} className="text-sm underline">
        {isLogin ? 'Create an account' : 'I already have an account'}
      </Link>
    </main>
  );
}

// Separate keys, so typed values and errors do not carry over between the two pages.
export const LoginPage = () => <AuthForm key="login" mode="login" />;
export const RegisterPage = () => <AuthForm key="register" mode="register" />;
